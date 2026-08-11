"""
utils.py
--------
Shared helper functions used across the benchmark suite: filesystem
scanning, FFmpeg/FFprobe discovery, human-readable formatting, and
small numeric helpers. Keeping these in one place avoids duplicating
logic between encoder.py, metrics.py, benchmark.py and gui.py.
"""

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Dict, List, Optional


# Video file extensions the dataset scanner will pick up.
SUPPORTED_EXTENSIONS = {".mp4", ".mov", ".mkv", ".avi", ".m4v"}


def find_executable(name: str) -> Optional[str]:
    """
    Return the absolute path to an executable (ffmpeg/ffprobe) if it is
    on the system PATH, otherwise None. Used at startup to fail fast
    with a clear message instead of a cryptic subprocess error later.
    """
    return shutil.which(name)


def check_ffmpeg_installed() -> Dict[str, Optional[str]]:
    """
    Verify that both ffmpeg and ffprobe are available and report which
    codecs they were built with. Returns a dict the GUI/CLI can use to
    show a friendly "environment check" panel before a benchmark run.
    """
    ffmpeg_path = find_executable("ffmpeg")
    ffprobe_path = find_executable("ffprobe")

    result = {
        "ffmpeg_path": ffmpeg_path,
        "ffprobe_path": ffprobe_path,
        "libx264": False,
        "libx265": False,
        "libvpx_vp9": False,
        "libaom_av1": False,
        "libsvtav1": False,
    }

    if ffmpeg_path is None:
        return result

    try:
        proc = subprocess.run(
            [ffmpeg_path, "-hide_banner", "-encoders"],
            capture_output=True, text=True, timeout=15
        )
        listing = proc.stdout
        result["libx264"] = "libx264" in listing
        result["libx265"] = "libx265" in listing
        result["libvpx_vp9"] = "libvpx-vp9" in listing
        result["libaom_av1"] = "libaom-av1" in listing
        result["libsvtav1"] = "libsvtav1" in listing
    except Exception:
        pass

    return result


def scan_dataset_folder(folder: str) -> List[str]:
    """
    Scan a folder (non-recursive) for supported video files and return
    a sorted list of absolute paths. Non-existent folders return an
    empty list rather than raising, so the GUI can show "0 videos
    found" instead of crashing.
    """
    path = Path(folder)
    if not path.is_dir():
        return []

    videos = [
        str(p.resolve())
        for p in sorted(path.iterdir())
        if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS
    ]
    return videos


def probe_video(ffprobe_path: str, video_path: str) -> Dict:
    """
    Run ffprobe on a video and return a dict with duration (seconds),
    width, height, total frame count and average frame rate. Used to
    compute encoding FPS and to size the metrics report.
    """
    cmd = [
        ffprobe_path, "-v", "error",
        "-select_streams", "v:0",
        "-show_entries", "stream=width,height,r_frame_rate,nb_frames,duration",
        "-show_entries", "format=duration",
        "-of", "json",
        video_path,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    data = json.loads(proc.stdout or "{}")

    stream = (data.get("streams") or [{}])[0]
    fmt = data.get("format", {})

    # r_frame_rate arrives as "30/1" style fraction; convert to float.
    fps = 0.0
    rate_str = stream.get("r_frame_rate", "0/1")
    try:
        num, den = rate_str.split("/")
        den = float(den)
        fps = float(num) / den if den else 0.0
    except (ValueError, ZeroDivisionError):
        fps = 0.0

    duration = float(stream.get("duration") or fmt.get("duration") or 0.0)
    nb_frames = stream.get("nb_frames")
    frame_count = int(nb_frames) if nb_frames and str(nb_frames).isdigit() else int(duration * fps)

    return {
        "width": int(stream.get("width", 0) or 0),
        "height": int(stream.get("height", 0) or 0),
        "fps": round(fps, 3),
        "duration_sec": round(duration, 3),
        "frame_count": frame_count,
    }


def human_size(num_bytes: float) -> str:
    """Convert a byte count into a human-readable string (KB/MB/GB)."""
    step = 1024.0
    for unit in ("B", "KB", "MB", "GB"):
        if abs(num_bytes) < step:
            return f"{num_bytes:.2f} {unit}"
        num_bytes /= step
    return f"{num_bytes:.2f} TB"


def file_size_bytes(path: str) -> int:
    """Return file size in bytes, or 0 if the file does not exist."""
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def compression_ratio(original_bytes: int, encoded_bytes: int) -> float:
    """
    Compression ratio expressed as original_size / encoded_size.
    A ratio of 4.0 means the encoded file is a quarter of the original.
    Returns 0.0 if the encoded size is 0 (failed encode) to avoid a
    ZeroDivisionError propagating into the results table.
    """
    if encoded_bytes <= 0:
        return 0.0
    return round(original_bytes / encoded_bytes, 4)


def ensure_dir(path: str) -> str:
    """Create a directory (including parents) if it doesn't exist."""
    os.makedirs(path, exist_ok=True)
    return path


def safe_stem(path: str) -> str:
    """Return a filename stem safe for use in output filenames."""
    return Path(path).stem.replace(" ", "_")
