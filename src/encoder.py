"""
encoder.py
----------
Wraps FFmpeg to encode a video with one of four codecs (H.264, H.265,
VP9, AV1) and to time a subsequent decode pass. While the FFmpeg
subprocess runs, a background thread samples CPU% and RSS memory via
psutil so we can report peak RAM and average CPU utilization for
each encode, which plain FFmpeg output does not give us.
"""

import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

import psutil

from src.utils import file_size_bytes, safe_stem


# ---------------------------------------------------------------------------
# Codec profiles
# ---------------------------------------------------------------------------
# Each profile maps a human-facing codec name to the FFmpeg encoder name,
# a set of "reasonable default" quality/speed flags, and the container
# extension to use. CRF values are chosen to land in a broadly comparable
# perceptual-quality band across codecs (they are NOT bit-exact matches;
# true iso-quality comparison would require a CRF sweep, which is noted
# as future work in the project report).
CODEC_PROFILES: Dict[str, Dict] = {
    "H264": {
        "label": "H.264 / AVC (libx264)",
        "encoder": "libx264",
        "extra_args": ["-preset", "medium", "-crf", "23", "-pix_fmt", "yuv420p"],
        "extension": ".mp4",
    },
    "H265": {
        "label": "H.265 / HEVC (libx265)",
        "encoder": "libx265",
        "extra_args": ["-preset", "medium", "-crf", "28", "-pix_fmt", "yuv420p"],
        "extension": ".mp4",
    },
    "VP9": {
        "label": "VP9 (libvpx-vp9)",
        "encoder": "libvpx-vp9",
        "extra_args": ["-b:v", "0", "-crf", "31", "-cpu-used", "4",
                        "-row-mt", "1", "-pix_fmt", "yuv420p"],
        "extension": ".webm",
    },
    "AV1": {
        "label": "AV1 (libsvtav1)",
        "encoder": "libsvtav1",
        "extra_args": ["-preset", "8", "-crf", "35", "-pix_fmt", "yuv420p"],
        "extension": ".mkv",
        # Fallback used automatically if libsvtav1 isn't built into ffmpeg.
        "fallback_encoder": "libaom-av1",
        "fallback_extra_args": ["-crf", "35", "-b:v", "0", "-cpu-used", "6",
                                 "-row-mt", "1", "-pix_fmt", "yuv420p"],
    },
}


@dataclass
class ResourceSample:
    """A single CPU/RAM sample taken while a subprocess is running."""
    cpu_percent: float
    rss_mb: float


@dataclass
class ProcessMetrics:
    """Aggregated resource usage collected across a subprocess's lifetime."""
    samples: List[ResourceSample] = field(default_factory=list)

    @property
    def avg_cpu_percent(self) -> float:
        if not self.samples:
            return 0.0
        return round(sum(s.cpu_percent for s in self.samples) / len(self.samples), 2)

    @property
    def peak_rss_mb(self) -> float:
        if not self.samples:
            return 0.0
        return round(max(s.rss_mb for s in self.samples), 2)

    @property
    def avg_rss_mb(self) -> float:
        if not self.samples:
            return 0.0
        return round(sum(s.rss_mb for s in self.samples) / len(self.samples), 2)


class ResourceMonitor:
    """
    Polls a running child process (and its children, since ffmpeg with
    some codecs spawns helper threads/processes) for CPU% and RSS at a
    fixed interval on a background thread. Call start() right after
    Popen, then stop() once the process has exited to get the collected
    ProcessMetrics.
    """

    def __init__(self, pid: int, interval: float = 0.2):
        self.pid = pid
        self.interval = interval
        self.metrics = ProcessMetrics()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def _poll_loop(self):
        try:
            proc = psutil.Process(self.pid)
        except psutil.NoSuchProcess:
            return

        # Prime cpu_percent (first call always returns 0.0 by design,
        # since psutil needs a time delta between two calls to compute
        # a percentage). A short warm-up sleep ensures that even very
        # fast jobs (sub-second decodes of small clips) get at least
        # one meaningful sample instead of a misleading 0.0%.
        try:
            proc.cpu_percent(interval=None)
        except psutil.Error:
            pass
        time.sleep(min(self.interval, 0.1))

        while not self._stop_event.is_set():
            try:
                cpu = proc.cpu_percent(interval=None)
                rss = proc.memory_info().rss / (1024 * 1024)
                # Include any child processes ffmpeg may have spawned.
                for child in proc.children(recursive=True):
                    try:
                        cpu += child.cpu_percent(interval=None)
                        rss += child.memory_info().rss / (1024 * 1024)
                    except psutil.Error:
                        continue
                self.metrics.samples.append(ResourceSample(cpu, rss))
            except psutil.Error:
                break
            time.sleep(self.interval)

    def start(self):
        self._thread = threading.Thread(target=self._poll_loop, daemon=True)
        self._thread.start()

    def stop(self) -> ProcessMetrics:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=2)
        return self.metrics


def _resolve_profile(codec_key: str, available_encoders: Dict[str, bool]) -> Dict:
    """
    Return the profile to actually use for a codec, swapping AV1 to its
    libaom fallback if libsvtav1 was not compiled into the local FFmpeg.
    """
    profile = dict(CODEC_PROFILES[codec_key])
    if codec_key == "AV1" and not available_encoders.get("libsvtav1", False):
        profile["encoder"] = profile["fallback_encoder"]
        profile["extra_args"] = profile["fallback_extra_args"]
    return profile


def build_encode_command(input_path: str, output_path: str, codec_key: str,
                          available_encoders: Dict[str, bool]) -> List[str]:
    """Construct the full FFmpeg CLI argument list for one encode job."""
    profile = _resolve_profile(codec_key, available_encoders)
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-i", input_path,
        "-c:v", profile["encoder"],
        *profile["extra_args"],
        "-an",  # audio stripped: this benchmark is video-codec focused
        output_path,
    ]
    return cmd


def encode_video(input_path: str, output_dir: str, codec_key: str,
                  available_encoders: Dict[str, bool]) -> Dict:
    """
    Encode a single video with the given codec, monitoring wall-clock
    time, average CPU% and peak RAM during the run.

    Returns a dict with: output_path, encode_time_sec, avg_cpu_percent,
    peak_ram_mb, encoded_size_bytes, success, error (if any).
    """
    profile = _resolve_profile(codec_key, available_encoders)
    stem = safe_stem(input_path)
    output_path = str(Path(output_dir) / f"{stem}_{codec_key}{profile['extension']}")
    cmd = build_encode_command(input_path, output_path, codec_key, available_encoders)

    start = time.perf_counter()
    try:
        process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        monitor = ResourceMonitor(process.pid)
        monitor.start()
        _, stderr = process.communicate()
        metrics = monitor.stop()
        elapsed = time.perf_counter() - start

        success = process.returncode == 0 and file_size_bytes(output_path) > 0
        return {
            "output_path": output_path if success else None,
            "encode_time_sec": round(elapsed, 3),
            "avg_cpu_percent": metrics.avg_cpu_percent,
            "peak_ram_mb": metrics.peak_rss_mb,
            "avg_ram_mb": metrics.avg_rss_mb,
            "encoded_size_bytes": file_size_bytes(output_path) if success else 0,
            "success": success,
            "error": None if success else stderr.decode(errors="ignore")[-500:],
        }
    except FileNotFoundError:
        return {
            "output_path": None, "encode_time_sec": 0.0, "avg_cpu_percent": 0.0,
            "peak_ram_mb": 0.0, "avg_ram_mb": 0.0, "encoded_size_bytes": 0,
            "success": False, "error": "ffmpeg executable not found on PATH.",
        }


def decode_video(encoded_path: str) -> Dict:
    """
    Decode an encoded file to a null muxer (no disk output) and time it.
    This measures pure decoding cost, isolating it from re-encoding.
    """
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-i", encoded_path, "-f", "null", "-",
    ]
    start = time.perf_counter()
    try:
        process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        monitor = ResourceMonitor(process.pid)
        monitor.start()
        _, stderr = process.communicate()
        metrics = monitor.stop()
        elapsed = time.perf_counter() - start
        success = process.returncode == 0
        return {
            "decode_time_sec": round(elapsed, 3),
            "decode_avg_cpu_percent": metrics.avg_cpu_percent,
            "success": success,
            "error": None if success else stderr.decode(errors="ignore")[-500:],
        }
    except FileNotFoundError:
        return {
            "decode_time_sec": 0.0, "decode_avg_cpu_percent": 0.0,
            "success": False, "error": "ffmpeg executable not found on PATH.",
        }
