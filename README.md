# Video Codec Benchmark

**Performance Evaluation of Modern Video Codecs for Compression Efficiency and Encoding Performance**

A 1-credit Performance Engineering Lab project that benchmarks four modern video codecs — **H.264**, **H.265/HEVC**, **VP9** and **AV1** — across encoding time, decoding time, compression ratio, bitrate, CPU/RAM usage, encoding FPS, and objective quality (PSNR, SSIM). Results are exported to CSV, plotted as comparison charts, and viewable through a CustomTkinter dashboard.

---

## 1. Project Structure

```
VideoCodecBenchmark/
├── dataset/              # Put your input .mp4/.mov/.mkv/.avi files here
├── outputs/               # Encoded output videos land here
├── graphs/                 # Generated comparison charts (PNG)
├── reports/                # (reserved for exported summary reports)
├── csv/                    # benchmark_results.csv (raw per-video results)
├── src/
│   ├── encoder.py          # FFmpeg codec profiles + encode/decode + CPU/RAM monitor
│   ├── metrics.py          # PSNR/SSIM (FFmpeg filters + OpenCV/scikit-image cross-check)
│   ├── charts.py           # Matplotlib chart generation
│   ├── benchmark.py        # Orchestrates dataset scan -> encode -> metrics -> CSV
│   ├── gui.py               # CustomTkinter dashboard
│   └── utils.py             # Shared helpers (ffprobe, file scanning, formatting)
├── docs/
│   └── PROJECT_REPORT.md   # Abstract, literature survey, methodology, results, IEEE references
├── requirements.txt
├── README.md
└── main.py                  # Entry point (GUI by default, --cli for headless mode)
```

## 2. Prerequisites

### 2.1 Python

Python 3.10+ is recommended (the project was developed and tested against Python 3.12).

### 2.2 FFmpeg

FFmpeg is the encoding/decoding backend and **must be installed separately** — it is not a pip package. It must be built with `libx264`, `libx265`, `libvpx` and either `libsvtav1` (preferred, much faster) or `libaom-av1`.

**Windows**
1. Download a full/GPL build from https://www.gyan.dev/ffmpeg/builds/ (the "full" build includes all codecs used here).
2. Extract it, e.g. to `C:\ffmpeg`.
3. Add `C:\ffmpeg\bin` to your `PATH` environment variable (Settings → System → About → Advanced system settings → Environment Variables).
4. Open a **new** terminal and confirm with `ffmpeg -version`.

**macOS**
```bash
brew install ffmpeg
```

**Linux (Debian/Ubuntu)**
```bash
sudo apt update && sudo apt install ffmpeg
```

Verify all four encoders are present:
```bash
ffmpeg -hide_banner -encoders | grep -E "libx264|libx265|libvpx-vp9|libsvtav1|libaom-av1"
```
If `libsvtav1` is missing, the project automatically falls back to `libaom-av1` for the AV1 codec (slower, but produces valid results).

### 2.3 Python packages

From the project root:
```bash
pip install -r requirements.txt
```

## 3. Preparing the Dataset

Drop any `.mp4`, `.mov`, `.mkv`, `.avi` or `.m4v` files into `dataset/`. The benchmark scans this folder (non-recursively) automatically. Videos of different resolutions and lengths can be mixed; each is benchmarked independently and then averaged into the per-codec summary.

If you don't have test footage handy, FFmpeg can generate a synthetic clip for a quick trial run:
```bash
ffmpeg -f lavfi -i "testsrc2=size=1280x720:rate=30:duration=10" -pix_fmt yuv420p dataset/sample.mp4
```

## 4. Running the Benchmark

### GUI (recommended)
```bash
python main.py
```
This opens the dashboard with three tabs:
- **Dashboard** — pick the dataset folder, choose which codecs to include, start the run, watch the progress bar and live log.
- **Results** — a per-codec summary table and a full per-video detail table; `Export CSV` saves results anywhere you choose.
- **Charts** — `Generate Graphs` renders every comparison chart and lets you flip through them with a dropdown.

The benchmark runs on a background thread so the UI never freezes, even during a multi-minute encode.

### Headless / CLI mode
```bash
python main.py --cli
```
Runs the same pipeline without a UI — useful for automated or remote runs. Results still land in `csv/benchmark_results.csv` and `graphs/`.

## 5. What Gets Measured

| Metric | How it's measured |
|---|---|
| Encoding time | Wall-clock time around the FFmpeg encode subprocess |
| Decoding time | Wall-clock time decoding the encoded file to a null muxer (`-f null -`) |
| Compression ratio | `original_size / encoded_size` |
| Bitrate | `encoded_size_bits / duration` |
| Encoding FPS | `frame_count / encode_time` |
| CPU utilization | Sampled every 0.2s via `psutil`, including any FFmpeg child processes |
| Peak / average RAM | Sampled the same way, using RSS memory |
| PSNR / SSIM | Primary: FFmpeg's own `psnr`/`ssim` filters (frame rate normalized — see note below). Cross-check: OpenCV frame sampling + scikit-image `peak_signal_noise_ratio` / `structural_similarity` |

**Note on PSNR/SSIM across containers:** comparing an `.mp4` original against a `.webm` (VP9) or `.mkv` (AV1) output can silently misalign frames in FFmpeg's filters, because each container uses a different internal timebase. This project forces a constant frame rate on both inputs before filtering to avoid that pitfall — see `docs/PROJECT_REPORT.md` for the full explanation and the numbers that exposed the bug during development.

## 6. Codec Settings Used

| Codec | FFmpeg encoder | Settings |
|---|---|---|
| H.264 | `libx264` | `-preset medium -crf 23` |
| H.265 | `libx265` | `-preset medium -crf 28` |
| VP9 | `libvpx-vp9` | `-crf 31 -b:v 0 -cpu-used 4 -row-mt 1` |
| AV1 | `libsvtav1` (fallback `libaom-av1`) | `-preset 8 -crf 35` |

These CRF values were chosen to land in a broadly comparable perceptual-quality band across codecs, not to guarantee bit-exact iso-quality. A CRF sweep per codec (encoding each video at several CRF values and comparing rate-distortion curves) is noted as future work in the project report.

## 7. Known Limitations

- CRF-based comparison approximates iso-quality; true iso-quality analysis needs a CRF/QP sweep per codec.
- On very short clips (a few seconds), CPU% and decode-time samples have limited resolution — use clips of at least 10-15 seconds for stable numbers.
- The OpenCV/scikit-image cross-check for PSNR/SSIM can fail to decode AV1 on some systems (OpenCV's bundled FFmpeg build may lack full AV1 software-decode support) — when this happens, the field is reported as empty rather than the run failing, and the primary FFmpeg-filter metric is unaffected.

## 8. Documentation

See `docs/PROJECT_REPORT.md` for the abstract, problem statement, objectives, literature survey (with IEEE-format references), methodology, system architecture, experimental setup, results, analysis, conclusion and future scope.
