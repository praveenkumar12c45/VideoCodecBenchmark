"""
charts.py
---------
Generates every comparison chart the project spec asks for, as PNG
files saved into the graphs/ folder. All charts are built from the
per-codec summary DataFrame (see benchmark.summarize_by_codec) so
they represent an average across every video in the dataset.
"""

from pathlib import Path
from typing import Dict, List

import matplotlib
matplotlib.use("Agg")  # headless backend; safe to import before a display exists
import matplotlib.pyplot as plt
import pandas as pd

from src.utils import ensure_dir

# Consistent color per codec across every chart, so a viewer can tell
# codecs apart at a glance without re-reading the legend each time.
CODEC_COLORS = {
    "H264": "#4C72B0",
    "H265": "#DD8452",
    "VP9": "#55A868",
    "AV1": "#C44E52",
}


def _bar_chart(summary: pd.DataFrame, column: str, title: str, ylabel: str,
                filename: str, output_dir: str, higher_is_better: bool = False) -> str:
    """
    Shared bar-chart renderer used by every metric-specific chart
    function below. Bars are colored by codec and annotated with their
    value on top, since a bare bar chart makes small differences
    between codecs hard to read at a glance.
    """
    fig, ax = plt.subplots(figsize=(7, 4.5))
    colors = [CODEC_COLORS.get(c, "#888888") for c in summary["codec"]]
    bars = ax.bar(summary["codec_label"], summary[column], color=colors)

    for bar in bars:
        height = bar.get_height()
        ax.annotate(f"{height:,.2f}", xy=(bar.get_x() + bar.get_width() / 2, height),
                    xytext=(0, 4), textcoords="offset points",
                    ha="center", va="bottom", fontsize=9)

    suffix = " (higher is better)" if higher_is_better else ""
    ax.set_title(title + suffix, fontsize=12, fontweight="bold")
    ax.set_ylabel(ylabel)
    ax.set_xlabel("Codec")
    plt.xticks(rotation=15, ha="right")
    ax.grid(axis="y", linestyle="--", alpha=0.4)
    fig.tight_layout()

    out_path = str(Path(output_dir) / filename)
    fig.savefig(out_path, dpi=150)
    plt.close(fig)
    return out_path


def generate_all_charts(summary: pd.DataFrame, output_dir: str = "graphs") -> List[str]:
    """
    Generate every chart the assignment spec calls for and return the
    list of saved PNG paths. Charts are skipped gracefully (with a
    printed warning) if the summary is missing a column, so a partial
    benchmark run (e.g. one codec failed on every video) still
    produces the charts it can.
    """
    ensure_dir(output_dir)
    if summary.empty:
        return []

    chart_specs = [
        ("encode_time_sec", "Encoding Time Comparison", "Seconds", "encoding_time.png", False),
        ("decode_time_sec", "Decoding Time Comparison", "Seconds", "decoding_time.png", False),
        ("avg_cpu_percent", "Average CPU Utilization", "CPU %", "cpu_usage.png", False),
        ("peak_ram_mb", "Peak Memory Usage", "MB", "memory_usage.png", False),
        ("compression_ratio", "Compression Ratio", "Ratio (original / encoded)", "compression_ratio.png", True),
        ("encoded_size_bytes" if "encoded_size_bytes" in summary.columns else None,
         "Output File Size", "Bytes", "output_file_size.png", False),
        ("bitrate_kbps", "Average Bitrate", "kbps", "bitrate.png", False),
        ("psnr_db", "PSNR Comparison", "dB", "psnr.png", True),
        ("ssim", "SSIM Comparison", "SSIM (0-1)", "ssim.png", True),
        ("encoding_fps", "Encoding FPS Comparison", "Frames / second", "encoding_fps.png", True),
    ]

    saved_paths = []
    for column, title, ylabel, filename, higher_is_better in chart_specs:
        if column is None or column not in summary.columns:
            print(f"[charts] Skipping '{title}': column not present in summary.")
            continue
        path = _bar_chart(summary, column, title, ylabel, filename, output_dir, higher_is_better)
        saved_paths.append(path)

    return saved_paths


def generate_combined_efficiency_chart(summary: pd.DataFrame, output_dir: str = "graphs") -> str:
    """
    Scatter plot of compression ratio vs. encoding time, one point per
    codec, which is the classic "efficiency frontier" view used in
    codec literature: the best codec for a given use case sits toward
    the top-left (high compression, low encode time) or is chosen
    based on which axis matters more for the deployment target.
    """
    ensure_dir(output_dir)
    if summary.empty or "compression_ratio" not in summary.columns:
        return ""

    fig, ax = plt.subplots(figsize=(7, 5.5))
    for _, row in summary.iterrows():
        color = CODEC_COLORS.get(row["codec"], "#888888")
        ax.scatter(row["encode_time_sec"], row["compression_ratio"],
                   s=160, color=color, edgecolor="black", zorder=3)
        ax.annotate(row["codec_label"], (row["encode_time_sec"], row["compression_ratio"]),
                    xytext=(8, 6), textcoords="offset points", fontsize=9)

    ax.set_xlabel("Average Encoding Time (s) — lower is better")
    ax.set_ylabel("Compression Ratio — higher is better")
    ax.set_title("Compression Efficiency vs. Encoding Speed", fontsize=12, fontweight="bold")
    ax.grid(linestyle="--", alpha=0.4)
    fig.tight_layout()

    out_path = str(Path(output_dir) / "efficiency_frontier.png")
    fig.savefig(out_path, dpi=150)
    plt.close(fig)
    return out_path
