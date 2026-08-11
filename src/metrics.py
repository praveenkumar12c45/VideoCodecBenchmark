"""
metrics.py
----------
Quality and derived-performance metrics.

Two independent PSNR/SSIM methods are provided:

1. measure_quality_ffmpeg()  - uses FFmpeg's own `psnr` and `ssim`
   video filters. This is the primary method: it is fast, operates
   on every frame, and is the approach used in most codec literature
   (see docs/PROJECT_REPORT.md, Methodology section).

2. measure_quality_frame_sample() - an independent cross-check using
   OpenCV to decode a sample of frames and scikit-image to compute
   PSNR/SSIM per frame. Slower, so it only samples N frames, but it
   is useful as a sanity check because it does not depend on FFmpeg's
   filter graph and catches gross frame-count/resolution mismatches
   that would otherwise silently skew the primary method.

Both return None for a metric if it could not be computed (e.g. a
failed encode), so callers must handle missing values gracefully
rather than assuming a numeric result.
"""

import re
import subprocess
from typing import Dict, Optional

import cv2
import numpy as np
from skimage.metrics import peak_signal_noise_ratio, structural_similarity


def measure_quality_ffmpeg(original_path: str, encoded_path: str,
                            fps_hint: Optional[float] = None) -> Dict[str, Optional[float]]:
    """
    Run FFmpeg's psnr and ssim filters comparing the encoded file back
    against the original.

    IMPORTANT: when the original and encoded files sit in different
    containers (e.g. .mp4 vs .webm vs .mkv), each container uses a
    different internal timebase. FFmpeg's psnr/ssim filters align
    frames by presentation timestamp, and differing timebases cause
    rounding drift that silently misaligns frames -- FFmpeg prints
    "not matching timebases ... results may be incorrect" and the
    resulting PSNR/SSIM values are frequently several dB too low.
    We work around this by forcing both inputs to the same constant
    frame rate with -r before the filter, which was verified during
    development to bring FFmpeg's PSNR back in line with the
    independent OpenCV/scikit-image measurement (see
    measure_quality_frame_sample below and docs/PROJECT_REPORT.md,
    Methodology / Known Pitfalls).
    """
    result: Dict[str, Optional[float]] = {"psnr_db": None, "ssim": None}
    rate_args = ["-r", str(fps_hint)] if fps_hint else []

    # --- PSNR ---
    psnr_cmd = [
        "ffmpeg", "-hide_banner",
        *rate_args, "-i", encoded_path,
        *rate_args, "-i", original_path,
        "-lavfi", "psnr", "-f", "null", "-",
    ]
    try:
        proc = subprocess.run(psnr_cmd, capture_output=True, text=True, timeout=600)
        match = re.search(r"average:([\d.]+|inf)", proc.stderr)
        if match:
            val = match.group(1)
            result["psnr_db"] = float("inf") if val == "inf" else float(val)
    except (subprocess.SubprocessError, ValueError):
        pass

    # --- SSIM ---
    ssim_cmd = [
        "ffmpeg", "-hide_banner",
        *rate_args, "-i", encoded_path,
        *rate_args, "-i", original_path,
        "-lavfi", "ssim", "-f", "null", "-",
    ]
    try:
        proc = subprocess.run(ssim_cmd, capture_output=True, text=True, timeout=600)
        match = re.search(r"All:([\d.]+)", proc.stderr)
        if match:
            result["ssim"] = float(match.group(1))
    except (subprocess.SubprocessError, ValueError):
        pass

    return result


def _read_sampled_frames(video_path: str, num_samples: int):
    """Yield up to num_samples evenly spaced BGR frames from a video."""
    cap = cv2.VideoCapture(video_path)
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    if total <= 0:
        cap.release()
        return
    indices = np.linspace(0, total - 1, num=min(num_samples, total), dtype=int)
    for idx in indices:
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(idx))
        ok, frame = cap.read()
        if ok:
            yield frame
    cap.release()


def measure_quality_frame_sample(original_path: str, encoded_path: str,
                                  num_samples: int = 20) -> Dict[str, Optional[float]]:
    """
    Independent OpenCV + scikit-image cross-check. Samples matching
    frame indices from both videos, resizes the encoded frame to the
    original's resolution if they differ, and averages per-frame PSNR
    and SSIM (computed on grayscale to keep it fast and comparable to
    the luma-plane convention most codec papers report).
    """
    orig_frames = list(_read_sampled_frames(original_path, num_samples))
    enc_frames = list(_read_sampled_frames(encoded_path, num_samples))

    if not orig_frames or not enc_frames:
        return {"psnr_db_sampled": None, "ssim_sampled": None}

    n = min(len(orig_frames), len(enc_frames))
    psnr_values, ssim_values = [], []

    for i in range(n):
        orig = cv2.cvtColor(orig_frames[i], cv2.COLOR_BGR2GRAY)
        enc = cv2.cvtColor(enc_frames[i], cv2.COLOR_BGR2GRAY)
        if enc.shape != orig.shape:
            enc = cv2.resize(enc, (orig.shape[1], orig.shape[0]))

        try:
            psnr_values.append(peak_signal_noise_ratio(orig, enc))
        except (ValueError, ZeroDivisionError):
            pass
        try:
            ssim_values.append(structural_similarity(orig, enc))
        except ValueError:
            pass

    return {
        "psnr_db_sampled": round(float(np.mean(psnr_values)), 3) if psnr_values else None,
        "ssim_sampled": round(float(np.mean(ssim_values)), 4) if ssim_values else None,
    }


def compute_bitrate_kbps(size_bytes: int, duration_sec: float) -> float:
    """Average bitrate in kbps given the encoded file size and duration."""
    if duration_sec <= 0:
        return 0.0
    return round((size_bytes * 8 / 1000) / duration_sec, 2)


def compute_encoding_fps(frame_count: int, encode_time_sec: float) -> float:
    """Frames encoded per second of wall-clock encoding time."""
    if encode_time_sec <= 0:
        return 0.0
    return round(frame_count / encode_time_sec, 2)
