"""
main.py
-------
Entry point for the Video Codec Benchmark suite.

Usage:
    python main.py            -> launches the CustomTkinter GUI
    python main.py --cli      -> runs a headless benchmark using
                                  src/benchmark.py directly (useful for
                                  scripted/CI runs, or if Tkinter is
                                  unavailable on the machine)

Run this from the project root (VideoCodecBenchmark/) so the relative
dataset/, outputs/, graphs/, csv/ folders resolve correctly.
"""

import sys

from src.utils import check_ffmpeg_installed


def _print_environment_report():
    env = check_ffmpeg_installed()
    print("=" * 60)
    print("Video Codec Benchmark - Environment Check")
    print("=" * 60)
    if not env["ffmpeg_path"]:
        print("FFmpeg was NOT found on your PATH.")
        print("Install it and make sure 'ffmpeg' runs from a terminal:")
        print("  Windows : https://www.gyan.dev/ffmpeg/builds/ (add the")
        print("            bin/ folder to your PATH environment variable)")
        print("  macOS   : brew install ffmpeg")
        print("  Linux   : sudo apt install ffmpeg")
        sys.exit(1)

    print(f"FFmpeg found at: {env['ffmpeg_path']}")
    print(f"FFprobe found at: {env['ffprobe_path']}")
    print(f"  H.264 (libx264)      : {'OK' if env['libx264'] else 'MISSING'}")
    print(f"  H.265 (libx265)      : {'OK' if env['libx265'] else 'MISSING'}")
    print(f"  VP9   (libvpx-vp9)   : {'OK' if env['libvpx_vp9'] else 'MISSING'}")
    print(f"  AV1   (libsvtav1)    : {'OK' if env['libsvtav1'] else 'fallback to libaom-av1'}")
    print(f"  AV1   (libaom-av1)   : {'OK' if env['libaom_av1'] else 'MISSING'}")
    print("=" * 60)


def run_cli():
    from src.benchmark import run_benchmark, summarize_by_codec
    from src.charts import generate_all_charts, generate_combined_efficiency_chart

    _print_environment_report()
    df = run_benchmark(
        dataset_folder="dataset",
        on_log=print,
        on_progress=lambda label, done, total: print(f"[{done}/{total}] {label}"),
    )
    summary = summarize_by_codec(df)
    print("\n=== Per-codec summary (averaged across all videos) ===")
    print(summary.to_string(index=False))

    charts = generate_all_charts(summary)
    generate_combined_efficiency_chart(summary)
    print(f"\nGenerated {len(charts) + 1} charts in graphs/")
    print("Full per-video results saved to csv/benchmark_results.csv")


def run_gui():
    _print_environment_report()
    from src.gui import launch_app
    launch_app()


if __name__ == "__main__":
    if "--cli" in sys.argv:
        run_cli()
    else:
        run_gui()
