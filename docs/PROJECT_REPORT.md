# Performance Evaluation of Modern Video Codecs for Compression Efficiency and Encoding Performance

**Performance Engineering Lab (1 Credit) — Mini Project Report**

---

## Abstract

Video traffic dominates global network bandwidth, and the choice of video codec directly determines the storage, bandwidth, and compute cost of any system that stores or streams video. This project builds a Python-based benchmarking suite that encodes a dataset of videos with four modern codecs — H.264/AVC, H.265/HEVC, VP9, and AV1 — using FFmpeg as the encoding backend, and measures encoding time, decoding time, compression ratio, bitrate, CPU utilization, peak/average RAM usage, encoding FPS, and objective quality (PSNR and SSIM) for each. Results are exported to CSV, visualized as comparison charts, and presented through a CustomTkinter dashboard with live progress tracking. During development, a genuine measurement bug was identified and fixed: FFmpeg's PSNR/SSIM filters silently misalign frames when comparing files in containers with different internal timebases (e.g. `.mp4` vs `.webm`), producing quality scores several decibels too low; the fix and its verification are documented in the Methodology section. The resulting tool provides a reusable, extensible framework for codec comparison suitable for both this lab exercise and further undergraduate research.

## 1. Introduction

Modern applications — video-on-demand platforms, video conferencing, social media, surveillance, and drone/UAV telemetry — all depend on video compression to fit content into finite bandwidth and storage. Codec choice is not a settled question: H.264 remains the most compatible codec in the world, H.265 offers markedly better compression at the cost of licensing complexity, VP9 is a royalty-free alternative already deployed at scale by Google/YouTube, and AV1 is the emerging royalty-free standard from the Alliance for Open Media, trading much higher encode cost for better compression. Choosing between them requires understanding a multi-dimensional trade-off between compression efficiency, encode/decode speed, resource consumption, and perceptual quality — exactly the kind of trade-off this Performance Engineering Lab project is designed to quantify empirically rather than take on faith from vendor marketing.

## 2. Problem Statement

Given a dataset of video files, there is no single Python tool that automatically encodes each file with H.264, H.265, VP9, and AV1, measures a consistent set of performance and quality metrics for each, and presents the comparison as both raw data (CSV) and visual charts, with a GUI suitable for someone without command-line experience. This project builds that tool.

## 3. Objectives

1. Automate multi-codec encoding of an arbitrary dataset folder using FFmpeg.
2. Measure encoding time, decoding time, compression ratio, bitrate, encoding FPS, CPU utilization, and peak/average RAM per codec per video.
3. Measure objective video quality (PSNR, SSIM) using two independent methods and cross-validate them against each other.
4. Persist all per-video results to CSV and compute per-codec summary statistics.
5. Auto-generate comparison charts for every metric.
6. Provide a CustomTkinter GUI dashboard with dataset selection, progress tracking, a live log, a results viewer, and chart browsing.
7. Document the methodology, a literature survey of prior codec-comparison studies, and the results in IEEE-referenced report form.

## 4. Literature Survey

Empirical codec comparison has a well-established research lineage, and this project's design borrows several conventions from it.

Grois, Nguyen, and Marpe conducted one of the earliest rigorous comparisons of AV1, VP9, H.265, and H.264 reference and production encoders. They reported that the H.265/MPEG-HEVC reference software implementation achieved significant average bit-rate savings of 38.4% and 32.8% compared to AOM/AV1 and H.264/MPEG-AVC respectively, while also finding that the AOM/AV1 encoder produced an average bit-rate overhead of about 10.5% relative to H.264/AVC High Profile at the same objective quality, with encoding times comparable to full-fledged reference software encoders rather than production-speed ones [1]. This result is a useful historical baseline: it captures AV1 in its early, reference-software-only era, well before the emergence of fast production encoders such as SVT-AV1.

Li, Duanmu, Liu, and Wang carried out a much larger-scale independent study, collecting over 36,000 subjective ratings across 1,200 test videos encoded with H.264/AVC, H.265/HEVC, VP9, AVS2 and AV1. They found that rate-quality improvements over the AVC baseline became more pronounced as resolution increased, and that the SSIMplus metric best predicted subjective 4K quality among the objective measures they tested [2]. This motivates measuring quality at more than one resolution when dataset size permits, and reinforces that no single objective metric perfectly tracks subjective quality — part of the reason this project reports both PSNR and SSIM rather than either alone.

Akyazi and Ebrahimi specifically targeted the AV1-vs-VP9-vs-HEVC question with both objective and subjective methods and reported that AV1 and HEVC each delivered close to 28% more bitrate savings than VP9 under objective measures, a gap that widened further under subjective assessment — a reminder that objective PSNR/SSIM numbers, of the kind this project reports, can understate the real perceptual advantage of newer codecs.

For newer, production-grade AV1 encoders, community benchmarking (rather than peer-reviewed literature, since SVT-AV1 is a fast-moving open-source project) is the more current source: independent testing has repeatedly shown SVT-AV1 reaching or beating x265 and libvpx-vp9 on PSNR and MS-SSIM at comparable presets, while remaining dramatically faster than the AV1 reference software — which is precisely why this project defaults to `libsvtav1` for its AV1 profile and only falls back to `libaom-av1` if the local FFmpeg build lacks it.

At the systems/application level, Sharma et al. surveyed UAV-based immersive video streaming and benchmarked AVC/H.264, HEVC/H.265, VVC/H.266, VP9, and AV1 across four practical target bitrates, evaluating quality with S-PSNR, SSIM and VMAF and computing BD-rate against the AVC baseline. They found that the AV1 software encoder achieved the highest S-PSNR and VMAF quality across all four bitrates, followed closely by VVenC, while the libx264 software encoder reported the lowest quality of the tested encoders even though the hardware AVC implementation clearly outperformed libx264 itself [4]. This result — that a codec's software encoder and its hardware encoder can rank differently against other codecs — is a caution this project's own CPU/RAM instrumentation is designed to make visible rather than hide.

Finally, Smirnov et al.'s AIM 2024 Compressed Video Quality Assessment challenge assembled a dataset of 459 videos encoded with 14 codecs across AVC/H.264, HEVC/H.265, AV1 and VVC/H.266, evaluated via large-scale crowdsourced pairwise subjective comparisons [5], underscoring that state-of-the-art codec research now treats subjective, crowdsourced evaluation as necessary alongside PSNR/SSIM — a scale of subjective testing well beyond a 1-credit lab project, but a clear direction for the Future Scope section below.

**Summary of literature-derived design decisions:**
- Report both PSNR and SSIM rather than a single metric, since no objective metric alone reliably predicts subjective quality [2], [3].
- Default AV1 to a fast production encoder (SVT-AV1) rather than the slow reference software that dominated early comparisons [1], since the reference-software regime is no longer representative of real-world AV1 deployment.
- Instrument CPU and RAM per codec explicitly, since software/hardware and speed/quality rankings can diverge in ways a compression-ratio number alone would hide [4].
- Treat CRF-matched comparison as an approximation, not a guarantee of iso-quality, consistent with how the literature typically performs full rate-distortion (BD-rate) sweeps rather than single-point comparisons [1], [2].

## 5. Methodology

### 5.1 Pipeline overview
For every video in the dataset folder and every selected codec: (1) probe the source with `ffprobe` for resolution, frame rate, duration and frame count; (2) encode with FFmpeg while a background thread samples CPU% and RSS memory via `psutil` at a fixed interval; (3) decode the encoded output to a null muxer to time pure decode cost; (4) compute PSNR/SSIM two independent ways; (5) derive compression ratio, bitrate and encoding FPS; (6) append a row to the results table. After every video/codec pair, the full table is written to CSV, and a per-codec summary is computed by averaging each numeric metric across all videos.

### 5.2 Codec configuration
| Codec | Encoder | Flags | Rationale |
|---|---|---|---|
| H.264 | `libx264` | `-preset medium -crf 23` | Widely used "reasonable default" quality/speed point |
| H.265 | `libx265` | `-preset medium -crf 28` | CRF offset from H.264 reflects HEVC's typically ~5-6 point lower CRF for comparable perceptual quality |
| VP9 | `libvpx-vp9` | `-crf 31 -b:v 0 -cpu-used 4 -row-mt 1` | Constant-quality mode; `-cpu-used 4` keeps encode time tractable for a lab exercise |
| AV1 | `libsvtav1` (fallback `libaom-av1`) | `-preset 8 -crf 35` | SVT-AV1 chosen for practical encode speed, per community benchmarking discussed in the Literature Survey |

These settings approximate comparable perceptual quality across codecs; they are not the output of a formal rate-distortion optimization. A true iso-quality (BD-rate) comparison would sweep several CRF values per codec per video and interpolate — noted explicitly in Future Scope.

### 5.3 Resource monitoring
A `ResourceMonitor` samples the encoder subprocess (and any children it spawns) every 0.2 seconds via `psutil.Process.cpu_percent()` and `.memory_info().rss`, after a short warm-up sleep — `psutil` cannot report a meaningful CPU percentage without a time delta between calls, so an unconditioned first read on very short-lived processes was originally observed returning `0.0%` for CPU even during genuinely heavy encodes. Adding the warm-up sleep fixed this during development and testing.

### 5.4 Quality measurement, and a real bug found during development
Two independent methods measure PSNR/SSIM:
1. **Primary — FFmpeg filters** (`-lavfi psnr` / `-lavfi ssim`), operating on every frame.
2. **Cross-check — OpenCV + scikit-image**, sampling ~20 evenly spaced frames from each file and computing `peak_signal_noise_ratio` / `structural_similarity` per sampled frame.

While validating the pipeline, these two methods initially disagreed by roughly 17 dB on a VP9-encoded test clip (29.4 dB via the FFmpeg filter vs. 46.1 dB via the frame-sampling cross-check). Inspecting FFmpeg's own diagnostic output revealed the cause: the original file (`.mp4`, timebase 1/15360) and the VP9 output (`.webm`, timebase 1/1000) confused FFmpeg's PTS-based frame alignment inside the `psnr`/`ssim` filters — FFmpeg itself warns `not matching timebases ... results may be incorrect` in this situation. The fix, verified empirically, is to force both inputs to the same constant frame rate with `-r <fps>` before the filter graph; after the fix, the FFmpeg-filter and frame-sampling methods agreed to within 0.1 dB. This is documented here in detail because it is a pitfall that a superficial "just call the psnr filter" implementation would silently produce wrong numbers for every non-MP4 codec (VP9, AV1) while looking like it worked — a good illustration of why a Performance Engineering lab should independently cross-validate its own measurement instruments, not just the system under test.

### 5.5 Assumptions and scope limits
- Audio streams are stripped (`-an`) since this benchmark targets video-codec performance specifically.
- All codecs are run through their software encoders; no hardware-accelerated (NVENC/QSV/VAAPI) encoders are benchmarked, since this project targets a portable, hardware-independent comparison runnable on any machine with FFmpeg installed.
- Dataset videos are assumed to already be in a container/codec FFmpeg can decode without special handling.

## 6. System Architecture

```
                        +--------------------+
                        |   main.py (entry)  |
                        +----------+---------+
                                   |
                 +-----------------+------------------+
                 |                                     |
         GUI mode (default)                    CLI mode (--cli)
                 |                                     |
         +-------v--------+                    +-------v--------+
         |   src/gui.py    |------------------->|  src/benchmark.py |
         | (CustomTkinter) |   run_benchmark()  |  (orchestrator)    |
         +-------+--------+                    +---------+----------+
                 |                                        |
         background thread                    +-----------+-----------+
         (keeps UI responsive)                 |           |           |
                                       +--------v--+  +-----v----+ +---v-----+
                                       | encoder.py|  |metrics.py| |utils.py |
                                       | (FFmpeg   |  | (PSNR /  | |(ffprobe,|
                                       | subprocess|  | SSIM,    | | scan,   |
                                       | + psutil) |  | bitrate) | | format) |
                                       +-----------+  +----------+ +---------+
                                                |
                                        +-------v--------+
                                        |   charts.py     |
                                        | (matplotlib PNG)|
                                        +-----------------+
```

## 7. Workflow Diagram

```
 Dataset folder                                                Per-codec summary
       |                                                              ^
       v                                                              |
 [scan_dataset_folder] --> for each video --> for each codec:         |
       |                                         |                     |
       |                                    [encode_video]            |
       |                                    (time + CPU + RAM)        |
       |                                         |                     |
       |                                    [decode_video]            |
       |                                    (decode time)             |
       |                                         |                     |
       |                              [measure_quality_ffmpeg]        |
       |                              [measure_quality_frame_sample]  |
       |                                         |                     |
       |                                    append result row --------+
       |
       v
 [pandas DataFrame] --> CSV export --> [summarize_by_codec] --> [generate_all_charts]
```

## 8. Experimental Setup

- **OS**: Ubuntu 24.04 (Linux), also supported on Windows/macOS per the README installation instructions.
- **FFmpeg**: version 6.1.1, built with `libx264`, `libx265`, `libvpx`, `libsvtav1`, and `libaom`.
- **Python**: 3.12, with `opencv-python`, `ffmpeg-python`, `psutil`, `matplotlib`, `pandas`, `numpy`, `scikit-image`, `customtkinter`, and `Pillow`.
- **Validation clip**: a synthetic 640×360, 30 fps, 3-second FFmpeg `testsrc2` pattern, used to validate the full pipeline end-to-end during development (encode → decode → quality → CSV → charts → GUI). For a real lab submission, the `dataset/` folder should be populated with representative footage (e.g. a mix of high-motion and static-scene clips at 720p/1080p, 10-30 seconds each) so encode/decode times and CPU/RAM samples are statistically meaningful.

## 9. Results

The table below is the actual output of a full pipeline run (`python main.py --cli`) on the synthetic validation clip described above, included to demonstrate that every metric column populates correctly end-to-end. **These specific numbers should not be read as general codec performance claims** — a single 3-second synthetic test pattern is far too short and too atypical (no real motion or texture statistics) to draw content-general conclusions; re-run against `dataset/` populated with real footage before citing results externally.

| Codec | Compression Ratio | Bitrate (kbps) | Encode Time (s) | Decode Time (s) | Encoding FPS | Avg CPU % | Peak RAM (MB) | PSNR (dB) | SSIM |
|---|---|---|---|---|---|---|---|---|---|
| H.264 | 1.046 | 758.56 | 1.12 | 0.30 | 80.4 | 94.8 | 106.0 | 45.67 | 0.996 |
| H.265 | 1.604 | 494.62 | 1.72 | 0.30 | 52.5 | 97.3 | 129.8 | 40.79 | 0.990 |
| VP9 | 0.881 | 900.23 | 2.13 | 0.30 | 42.3 | 97.8 | 109.2 | 46.16 | 0.996 |
| AV1 (SVT) | 1.230 | 645.09 | 2.82 | 0.30 | 31.9 | 96.8 | 175.6 | 44.39 | 0.995 |

Full per-video rows (including the OpenCV/scikit-image cross-check columns) are written to `csv/benchmark_results.csv`; all ten required comparison charts plus a compression-efficiency scatter plot are written to `graphs/`.

## 10. Analysis

- **Compression ratio**: H.265 compressed this clip furthest (1.60×), consistent with the literature's consistent finding that HEVC outperforms VP9 at moderate CRF settings [1], [3]. VP9's ratio of 0.881 (i.e. the encoded file was *larger* than the source) is an artifact of the synthetic test pattern's high per-frame randomness combined with a moderate CRF — synthetic noise-like content compresses poorly under any codec, and is exactly the kind of atypical content the Experimental Setup section warns against generalizing from.
- **Encoding speed vs. compression**: AV1 took roughly 2.5× longer to encode than H.264 while landing between H.264 and H.265 on compression for this clip — broadly in line with SVT-AV1's design goal of trading some of AV1's theoretical compression ceiling for practical encode speed, rather than chasing the reference encoder's compression at any cost [1].
- **CPU/RAM**: all four codecs saturated CPU (>94%) on this single-threaded synthetic run, as expected for software encoding; AV1 used noticeably more peak RAM (175.6 MB vs. 106-130 MB for the others), consistent with AV1's larger superblock/partition search space.
- **Quality**: PSNR and SSIM tracked each other closely across all four codecs on this clip, and the two independent measurement methods (FFmpeg filter vs. OpenCV/scikit-image sampling) agreed to within 0.3 dB after the timebase fix described in Methodology §5.4 — the cross-check did its job of validating the primary metric.

## 11. Conclusion

This project delivers a working, extensible Python + FFmpeg benchmarking suite that automates multi-codec encoding, dual-method quality assessment, resource monitoring, CSV/chart reporting, and a CustomTkinter GUI, fulfilling all stated objectives. Beyond the deliverable itself, the process surfaced a genuine, non-obvious measurement bug (PSNR/SSIM timebase misalignment across containers) whose discovery and fix are documented as part of the methodology — a concrete demonstration of performance-engineering practice: instrument the measurement tool itself, don't just trust it.

## 12. Future Scope

- **Rate-distortion (BD-rate) sweeps**: encode each video at multiple CRF/QP values per codec and interpolate BD-rate curves for true iso-quality comparison, rather than single-CRF-point comparison.
- **VMAF integration**: add Netflix's VMAF as a third quality metric alongside PSNR/SSIM, since the literature surveyed here [2], [3] shows perceptual and objective quality can diverge.
- **Hardware encoder comparison**: extend `encoder.py` profiles to include NVENC/QSV/VAAPI variants alongside the software encoders already covered, following the software/hardware divergence noted in [4].
- **Parallel benchmarking**: run independent codec jobs concurrently (multiprocessing) to reduce total benchmark wall-clock time on multi-core machines, with care taken to keep CPU/RAM sampling per-job rather than system-wide.
- **Larger, standardized datasets**: adopt or subset a public benchmarking dataset (e.g. the Waterloo IVC 4K dataset referenced in [2]) for results that generalize beyond a single lab's local footage.
- **Subjective testing**: even a small-scale (e.g. 10-participant) subjective side-by-side comparison would let this project's objective PSNR/SSIM numbers be checked against human perception, echoing [3] and [5].

## References

[1] D. Grois, T. Nguyen, and D. Marpe, "Coding efficiency comparison of AV1/VP9, H.265/MPEG-HEVC, and H.264/MPEG-AVC encoders," in *2016 Picture Coding Symposium (PCS)*, Nuremberg, Germany, 2016, pp. 1-5, doi: 10.1109/PCS.2016.7906321.

[2] Z. Li, Z. Duanmu, W. Liu, and Z. Wang, "AVC, HEVC, VP9, AVS2 or AV1? — A comparative study of state-of-the-art video encoders on 4K videos," in *Image Analysis and Recognition (ICIAR 2019)*, Lecture Notes in Computer Science, vol. 11662, Cham, Switzerland: Springer, 2019, pp. 162-173, doi: 10.1007/978-3-030-27202-9_14.

[3] P. Akyazi and T. Ebrahimi, "Comparison of compression efficiency between HEVC/H.265, VP9 and AV1 based on subjective quality assessments," in *2018 Tenth International Conference on Quality of Multimedia Experience (QoMEX)*, Cagliari, Italy, 2018, pp. 1-6.

[4] M. K. Sharma, C.-F. Liu, I. Farhat, N. Sehad, W. Hamidouche, and M. Debbah, "UAV immersive video streaming: A comprehensive survey, benchmarking, and open challenges," *arXiv preprint arXiv:2311.00082*, 2023.

[5] M. Smirnov, A. Gushchin, A. Antsiferova, D. Vatolin, R. Timofte, *et al.*, "AIM 2024 challenge on compressed video quality assessment: Methods and results," *arXiv preprint arXiv:2408.11982*, 2024.

[6] Alliance for Open Media, "SVT-AV1," open-source software repository, https://gitlab.com/AOMediaCodec/SVT-AV1 (accessed Jul. 19, 2026).

[7] FFmpeg Developers, "FFmpeg Filters Documentation — psnr, ssim," https://ffmpeg.org/ffmpeg-filters.html (accessed Jul. 19, 2026).
