"""
benchmark.py
------------
Orchestrates the end-to-end benchmark: scans a dataset folder, runs
every codec in CODEC_PROFILES against every video, collects all
metrics into a single pandas DataFrame, and writes that DataFrame to
CSV. This is the module both the GUI and a plain CLI run call into,
so the actual benchmarking logic only has to be written once.
"""

import time
from pathlib import Path
from typing import Callable, List, Optional

import pandas as pd

from src.encoder import CODEC_PROFILES, decode_video, encode_video
from src.metrics import (
    compute_bitrate_kbps,
    compute_encoding_fps,
    measure_quality_ffmpeg,
    measure_quality_frame_sample,
)
from src.utils import (
    check_ffmpeg_installed,
    compression_ratio,
    ensure_dir,
    file_size_bytes,
    human_size,
    probe_video,
    safe_stem,
    scan_dataset_folder,
)

ProgressCallback = Optional[Callable[[str, int, int], None]]
LogCallback = Optional[Callable[[str], None]]


def run_benchmark(
    dataset_folder: str,
    output_folder: str = "outputs",
    csv_folder: str = "csv",
    codecs: Optional[List[str]] = None,
    cross_check_quality: bool = True,
    on_progress: ProgressCallback = None,
    on_log: LogCallback = None,
) -> pd.DataFrame:
    """
    Run the full benchmark across every video in dataset_folder and
    every codec in `codecs` (defaults to all four).

    on_progress(current_label, done_count, total_count) is called after
    each encode/decode job so a GUI can drive a progress bar.
    on_log(message) is called with human-readable status lines for a
    live log window.

    Returns the results as a pandas DataFrame and also writes it to
    <csv_folder>/benchmark_results.csv.
    """
    codecs = codecs or list(CODEC_PROFILES.keys())

    def log(msg: str):
        if on_log:
            on_log(msg)

    ensure_dir(output_folder)
    ensure_dir(csv_folder)

    env = check_ffmpeg_installed()
    if not env["ffmpeg_path"] or not env["ffprobe_path"]:
        raise RuntimeError(
            "FFmpeg/FFprobe not found on PATH. Install FFmpeg and ensure "
            "it is reachable from the command line before running the benchmark."
        )

    videos = scan_dataset_folder(dataset_folder)
    if not videos:
        raise RuntimeError(f"No supported video files found in '{dataset_folder}'.")

    log(f"Found {len(videos)} video(s) in dataset folder.")
    log(f"FFmpeg encoders available: "
        f"H264={env['libx264']} H265={env['libx265']} "
        f"VP9={env['libvpx_vp9']} AV1(svt)={env['libsvtav1']} AV1(aom)={env['libaom_av1']}")

    total_jobs = len(videos) * len(codecs)
    done_jobs = 0
    rows = []

    for video_path in videos:
        video_name = Path(video_path).name
        info = probe_video(env["ffprobe_path"], video_path)
        original_size = file_size_bytes(video_path)
        log(f"\n=== {video_name} ({info['width']}x{info['height']}, "
            f"{info['fps']}fps, {info['duration_sec']}s, {human_size(original_size)}) ===")

        for codec_key in codecs:
            label = CODEC_PROFILES[codec_key]["label"]
            log(f"[{video_name}] Encoding with {label} ...")

            enc = encode_video(video_path, output_folder, codec_key, env)

            if not enc["success"]:
                log(f"[{video_name}] {label} FAILED: {enc['error']}")
                rows.append({
                    "video": video_name, "codec": codec_key, "codec_label": label,
                    "success": False, "error": enc["error"],
                })
                done_jobs += 1
                if on_progress:
                    on_progress(f"{video_name} / {label}", done_jobs, total_jobs)
                continue

            log(f"[{video_name}] {label} encoded in {enc['encode_time_sec']}s "
                f"(avg CPU {enc['avg_cpu_percent']}%, peak RAM {enc['peak_ram_mb']} MB)")

            dec = decode_video(enc["output_path"])
            log(f"[{video_name}] {label} decoded in {dec['decode_time_sec']}s")

            log(f"[{video_name}] {label} computing PSNR/SSIM ...")
            quality = measure_quality_ffmpeg(video_path, enc["output_path"], fps_hint=info["fps"])
            sampled = (measure_quality_frame_sample(video_path, enc["output_path"])
                       if cross_check_quality else {"psnr_db_sampled": None, "ssim_sampled": None})

            ratio = compression_ratio(original_size, enc["encoded_size_bytes"])
            bitrate = compute_bitrate_kbps(enc["encoded_size_bytes"], info["duration_sec"])
            enc_fps = compute_encoding_fps(info["frame_count"], enc["encode_time_sec"])

            rows.append({
                "video": video_name,
                "codec": codec_key,
                "codec_label": label,
                "success": True,
                "resolution": f"{info['width']}x{info['height']}",
                "source_fps": info["fps"],
                "duration_sec": info["duration_sec"],
                "original_size_bytes": original_size,
                "encoded_size_bytes": enc["encoded_size_bytes"],
                "compression_ratio": ratio,
                "bitrate_kbps": bitrate,
                "encode_time_sec": enc["encode_time_sec"],
                "decode_time_sec": dec["decode_time_sec"],
                "encoding_fps": enc_fps,
                "avg_cpu_percent": enc["avg_cpu_percent"],
                "peak_ram_mb": enc["peak_ram_mb"],
                "avg_ram_mb": enc["avg_ram_mb"],
                "decode_avg_cpu_percent": dec["decode_avg_cpu_percent"],
                "psnr_db": quality["psnr_db"],
                "ssim": quality["ssim"],
                "psnr_db_sampled": sampled.get("psnr_db_sampled"),
                "ssim_sampled": sampled.get("ssim_sampled"),
                "output_path": enc["output_path"],
                "error": None,
            })

            done_jobs += 1
            if on_progress:
                on_progress(f"{video_name} / {label}", done_jobs, total_jobs)

    df = pd.DataFrame(rows)
    csv_path = str(Path(csv_folder) / "benchmark_results.csv")
    df.to_csv(csv_path, index=False)
    log(f"\nBenchmark complete. Results saved to {csv_path}")
    return df


def summarize_by_codec(df: pd.DataFrame) -> pd.DataFrame:
    """
    Collapse per-video results into a per-codec summary (mean of each
    numeric metric across all videos), used for the GUI summary tab
    and the final comparison table in the report.
    """
    if df.empty:
        return df
    ok = df[df["success"] == True].copy()  # noqa: E712
    if ok.empty:
        return ok

    numeric_cols = [
        "compression_ratio", "bitrate_kbps", "encode_time_sec", "decode_time_sec",
        "encoding_fps", "avg_cpu_percent", "peak_ram_mb", "avg_ram_mb",
        "psnr_db", "ssim", "original_size_bytes", "encoded_size_bytes",
    ]
    summary = ok.groupby(["codec", "codec_label"])[numeric_cols].mean(numeric_only=True)
    summary = summary.round(3).reset_index()
    return summary


if __name__ == "__main__":
    # Minimal CLI entry point for running the benchmark without the GUI,
    # e.g. `python -m src.benchmark` from the project root with a
    # populated dataset/ folder.
    result_df = run_benchmark(
        dataset_folder="dataset",
        on_log=print,
        on_progress=lambda label, done, total: print(f"Progress: {done}/{total} ({label})"),
    )
    print("\n=== Per-codec summary ===")
    print(summarize_by_codec(result_df).to_string(index=False))
