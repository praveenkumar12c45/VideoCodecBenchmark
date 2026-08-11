"""
gui.py
------
CustomTkinter dashboard for the Video Codec Benchmark suite.

Layout: a sidebar-free tabbed window with three tabs -
  1. Dashboard - dataset selection, codec choice, run controls,
     progress bar, and a live scrolling log.
  2. Results   - a sortable table (ttk.Treeview) of every per-video
     result plus the per-codec summary, with an Export CSV button.
  3. Charts    - a dropdown to pick a generated chart and view it
     inline, plus a Generate Graphs button.

The actual benchmark runs on a background thread (benchmark.run_benchmark
does real subprocess work that would otherwise freeze the UI). Thread
-> UI communication goes through a queue.Queue, drained on the Tk main
loop via `after()`, which is the standard safe pattern for Tkinter
since Tkinter widgets are not thread-safe to touch directly from a
worker thread.
"""

import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import customtkinter as ctk
import pandas as pd
from PIL import Image

from src.benchmark import run_benchmark, summarize_by_codec
from src.charts import generate_all_charts, generate_combined_efficiency_chart
from src.encoder import CODEC_PROFILES
from src.utils import check_ffmpeg_installed, scan_dataset_folder

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")


class VideoCodecBenchmarkApp(ctk.CTk):
    def __init__(self):
        super().__init__()

        self.title("Video Codec Benchmark - Performance Engineering Lab")
        self.geometry("1180x720")
        self.minsize(980, 620)

        # --- shared state ---
        self.dataset_folder = tk.StringVar(value=str(Path("dataset").resolve()))
        self.codec_vars = {key: tk.BooleanVar(value=True) for key in CODEC_PROFILES}
        self.results_df: pd.DataFrame = pd.DataFrame()
        self.summary_df: pd.DataFrame = pd.DataFrame()
        self.ui_queue: "queue.Queue" = queue.Queue()
        self.worker_thread: threading.Thread = None
        self.chart_paths = {}
        self.current_ctk_image = None  # keep a reference so it isn't garbage collected

        self._build_layout()
        self._check_environment()
        self.after(100, self._drain_queue)

    # ------------------------------------------------------------------
    # Layout construction
    # ------------------------------------------------------------------
    def _build_layout(self):
        self.tabview = ctk.CTkTabview(self, width=1140, height=680)
        self.tabview.pack(padx=15, pady=15, fill="both", expand=True)

        self.tab_dashboard = self.tabview.add("Dashboard")
        self.tab_results = self.tabview.add("Results")
        self.tab_charts = self.tabview.add("Charts")

        self._build_dashboard_tab()
        self._build_results_tab()
        self._build_charts_tab()

    def _build_dashboard_tab(self):
        tab = self.tab_dashboard

        # --- Dataset selection row ---
        row1 = ctk.CTkFrame(tab, fg_color="transparent")
        row1.pack(fill="x", padx=10, pady=(10, 5))

        ctk.CTkLabel(row1, text="Dataset folder:", font=ctk.CTkFont(weight="bold")).pack(side="left")
        self.dataset_entry = ctk.CTkEntry(row1, textvariable=self.dataset_folder, width=560)
        self.dataset_entry.pack(side="left", padx=8)
        ctk.CTkButton(row1, text="Select Dataset", command=self._select_dataset).pack(side="left", padx=4)
        self.dataset_count_label = ctk.CTkLabel(row1, text="0 videos found")
        self.dataset_count_label.pack(side="left", padx=10)

        # --- Codec selection row ---
        row2 = ctk.CTkFrame(tab, fg_color="transparent")
        row2.pack(fill="x", padx=10, pady=5)
        ctk.CTkLabel(row2, text="Codecs to benchmark:", font=ctk.CTkFont(weight="bold")).pack(side="left")
        for key, profile in CODEC_PROFILES.items():
            ctk.CTkCheckBox(row2, text=profile["label"], variable=self.codec_vars[key]).pack(side="left", padx=8)

        # --- Environment status ---
        self.env_status_label = ctk.CTkLabel(tab, text="Checking FFmpeg environment ...",
                                              text_color="gray70", justify="left")
        self.env_status_label.pack(fill="x", padx=10, pady=(0, 5), anchor="w")

        # --- Action buttons row ---
        row3 = ctk.CTkFrame(tab, fg_color="transparent")
        row3.pack(fill="x", padx=10, pady=5)
        self.start_button = ctk.CTkButton(row3, text="Start Benchmark", fg_color="#2E8B57",
                                           hover_color="#256F46", command=self._start_benchmark)
        self.start_button.pack(side="left", padx=4)
        ctk.CTkButton(row3, text="View Results", command=lambda: self.tabview.set("Results")).pack(side="left", padx=4)
        ctk.CTkButton(row3, text="Export CSV", command=self._export_csv).pack(side="left", padx=4)
        ctk.CTkButton(row3, text="Generate Graphs", command=self._generate_graphs).pack(side="left", padx=4)

        # --- Progress bar ---
        self.progress_bar = ctk.CTkProgressBar(tab, width=1080)
        self.progress_bar.set(0)
        self.progress_bar.pack(fill="x", padx=10, pady=(15, 2))
        self.progress_label = ctk.CTkLabel(tab, text="Idle.")
        self.progress_label.pack(anchor="w", padx=10)

        # --- Live log window ---
        ctk.CTkLabel(tab, text="Live Log", font=ctk.CTkFont(weight="bold")).pack(anchor="w", padx=10, pady=(10, 0))
        self.log_box = ctk.CTkTextbox(tab, width=1080, height=340, font=ctk.CTkFont(family="Consolas", size=12))
        self.log_box.pack(fill="both", expand=True, padx=10, pady=(2, 10))
        self.log_box.configure(state="disabled")

    def _build_results_tab(self):
        tab = self.tab_results

        ctk.CTkLabel(tab, text="Per-Codec Performance Summary (averaged across all videos)",
                     font=ctk.CTkFont(weight="bold")).pack(anchor="w", padx=10, pady=(10, 5))

        style = ttk.Style()
        style.theme_use("default")
        style.configure("Treeview", background="#2b2b2b", foreground="white",
                         fieldbackground="#2b2b2b", rowheight=26)
        style.configure("Treeview.Heading", background="#1f1f1f", foreground="white")

        self.summary_tree = ttk.Treeview(tab, show="headings", height=6)
        self.summary_tree.pack(fill="x", padx=10, pady=5)

        ctk.CTkLabel(tab, text="Per-Video Detailed Results",
                     font=ctk.CTkFont(weight="bold")).pack(anchor="w", padx=10, pady=(15, 5))

        detail_frame = ctk.CTkFrame(tab)
        detail_frame.pack(fill="both", expand=True, padx=10, pady=5)
        self.detail_tree = ttk.Treeview(detail_frame, show="headings")
        vsb = ttk.Scrollbar(detail_frame, orient="vertical", command=self.detail_tree.yview)
        hsb = ttk.Scrollbar(detail_frame, orient="horizontal", command=self.detail_tree.xview)
        self.detail_tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        self.detail_tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        detail_frame.grid_rowconfigure(0, weight=1)
        detail_frame.grid_columnconfigure(0, weight=1)

    def _build_charts_tab(self):
        tab = self.tab_charts

        top = ctk.CTkFrame(tab, fg_color="transparent")
        top.pack(fill="x", padx=10, pady=10)
        ctk.CTkLabel(top, text="Chart:", font=ctk.CTkFont(weight="bold")).pack(side="left")
        self.chart_selector = ctk.CTkOptionMenu(top, values=["(none generated yet)"],
                                                 command=self._display_selected_chart)
        self.chart_selector.pack(side="left", padx=8)
        ctk.CTkButton(top, text="Generate Graphs", command=self._generate_graphs).pack(side="left", padx=8)

        self.chart_image_label = ctk.CTkLabel(tab, text="No chart generated yet.")
        self.chart_image_label.pack(fill="both", expand=True, padx=10, pady=10)

    # ------------------------------------------------------------------
    # Environment / dataset helpers
    # ------------------------------------------------------------------
    def _check_environment(self):
        env = check_ffmpeg_installed()
        if not env["ffmpeg_path"]:
            self.env_status_label.configure(
                text="⚠ FFmpeg not found on PATH. Install FFmpeg before running a benchmark.",
                text_color="#E5534B")
            self.start_button.configure(state="disabled")
        else:
            codecs_ok = ", ".join(
                name for name, key in
                [("H.264", "libx264"), ("H.265", "libx265"), ("VP9", "libvpx_vp9"),
                 ("AV1/SVT", "libsvtav1"), ("AV1/aom", "libaom_av1")]
                if env.get(key)
            )
            self.env_status_label.configure(
                text=f"✓ FFmpeg found at {env['ffmpeg_path']}. Available encoders: {codecs_ok}",
                text_color="#4CAF50")
        self._refresh_dataset_count()

    def _refresh_dataset_count(self):
        videos = scan_dataset_folder(self.dataset_folder.get())
        self.dataset_count_label.configure(text=f"{len(videos)} video(s) found")

    def _select_dataset(self):
        folder = filedialog.askdirectory(title="Select dataset folder")
        if folder:
            self.dataset_folder.set(folder)
            self._refresh_dataset_count()

    # ------------------------------------------------------------------
    # Benchmark execution (background thread)
    # ------------------------------------------------------------------
    def _start_benchmark(self):
        if self.worker_thread and self.worker_thread.is_alive():
            messagebox.showinfo("Benchmark running", "A benchmark is already in progress.")
            return

        selected_codecs = [k for k, v in self.codec_vars.items() if v.get()]
        if not selected_codecs:
            messagebox.showwarning("No codecs selected", "Select at least one codec to benchmark.")
            return

        videos = scan_dataset_folder(self.dataset_folder.get())
        if not videos:
            messagebox.showwarning("No videos found",
                                    f"No supported video files found in:\n{self.dataset_folder.get()}")
            return

        self._clear_log()
        self.progress_bar.set(0)
        self.progress_label.configure(text="Starting benchmark ...")
        self.start_button.configure(state="disabled", text="Running ...")

        self.worker_thread = threading.Thread(
            target=self._benchmark_worker,
            args=(self.dataset_folder.get(), selected_codecs),
            daemon=True,
        )
        self.worker_thread.start()

    def _benchmark_worker(self, dataset_folder: str, codecs):
        """Runs on a background thread; only ever pushes to ui_queue, never touches widgets directly."""
        def on_log(msg):
            self.ui_queue.put(("log", msg))

        def on_progress(label, done, total):
            self.ui_queue.put(("progress", (label, done, total)))

        try:
            df = run_benchmark(dataset_folder, codecs=codecs, on_progress=on_progress, on_log=on_log)
            self.ui_queue.put(("done", df))
        except Exception as exc:  # surfaced to the log + a message box on the main thread
            self.ui_queue.put(("error", str(exc)))

    def _drain_queue(self):
        """Polls the thread-safe queue and applies updates to widgets on the main thread."""
        try:
            while True:
                kind, payload = self.ui_queue.get_nowait()
                if kind == "log":
                    self._append_log(payload)
                elif kind == "progress":
                    label, done, total = payload
                    self.progress_bar.set(done / total if total else 0)
                    self.progress_label.configure(text=f"{done}/{total} jobs complete - last: {label}")
                elif kind == "done":
                    self._on_benchmark_complete(payload)
                elif kind == "error":
                    self._append_log(f"ERROR: {payload}")
                    messagebox.showerror("Benchmark failed", payload)
                    self.start_button.configure(state="normal", text="Start Benchmark")
        except queue.Empty:
            pass
        self.after(100, self._drain_queue)

    def _on_benchmark_complete(self, df: pd.DataFrame):
        self.results_df = df
        self.summary_df = summarize_by_codec(df)
        self.progress_label.configure(text="Benchmark complete.")
        self.start_button.configure(state="normal", text="Start Benchmark")
        self._populate_results_tables()
        messagebox.showinfo("Benchmark complete", "Benchmark finished. See the Results tab for details.")

    # ------------------------------------------------------------------
    # Logging helpers
    # ------------------------------------------------------------------
    def _clear_log(self):
        self.log_box.configure(state="normal")
        self.log_box.delete("1.0", "end")
        self.log_box.configure(state="disabled")

    def _append_log(self, msg: str):
        self.log_box.configure(state="normal")
        self.log_box.insert("end", msg + "\n")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    # ------------------------------------------------------------------
    # Results tab
    # ------------------------------------------------------------------
    def _populate_results_tables(self):
        self._fill_treeview(self.summary_tree, self.summary_df)
        display_cols = [c for c in self.results_df.columns if c != "output_path"]
        self._fill_treeview(self.detail_tree, self.results_df[display_cols] if not self.results_df.empty else self.results_df)

    @staticmethod
    def _fill_treeview(tree: ttk.Treeview, df: pd.DataFrame):
        tree.delete(*tree.get_children())
        tree["columns"] = list(df.columns)
        for col in df.columns:
            tree.heading(col, text=col)
            tree.column(col, width=max(90, min(200, len(col) * 10)), anchor="center")
        for _, row in df.iterrows():
            tree.insert("", "end", values=list(row))

    def _export_csv(self):
        if self.results_df.empty:
            messagebox.showwarning("No results", "Run a benchmark first.")
            return
        path = filedialog.asksaveasfilename(defaultextension=".csv",
                                             initialfile="benchmark_results.csv",
                                             filetypes=[("CSV files", "*.csv")])
        if path:
            self.results_df.to_csv(path, index=False)
            messagebox.showinfo("Exported", f"Results exported to:\n{path}")

    # ------------------------------------------------------------------
    # Charts tab
    # ------------------------------------------------------------------
    def _generate_graphs(self):
        if self.summary_df.empty:
            if self.results_df.empty:
                messagebox.showwarning("No results", "Run a benchmark first.")
                return
            self.summary_df = summarize_by_codec(self.results_df)

        paths = generate_all_charts(self.summary_df)
        eff_path = generate_combined_efficiency_chart(self.summary_df)
        if eff_path:
            paths.append(eff_path)

        self.chart_paths = {Path(p).stem.replace("_", " ").title(): p for p in paths}
        names = list(self.chart_paths.keys())
        if names:
            self.chart_selector.configure(values=names)
            self.chart_selector.set(names[0])
            self._display_selected_chart(names[0])
        self._append_log(f"Generated {len(paths)} chart(s) in graphs/.")
        self.tabview.set("Charts")

    def _display_selected_chart(self, chart_name: str):
        path = self.chart_paths.get(chart_name)
        if not path or not Path(path).exists():
            return
        img = Image.open(path)
        # Scale to fit the display area while preserving aspect ratio.
        max_w, max_h = 980, 560
        ratio = min(max_w / img.width, max_h / img.height, 1.0)
        display_size = (int(img.width * ratio), int(img.height * ratio))
        ctk_img = ctk.CTkImage(light_image=img, dark_image=img, size=display_size)
        self.current_ctk_image = ctk_img  # prevent garbage collection
        self.chart_image_label.configure(image=ctk_img, text="")


def launch_app():
    app = VideoCodecBenchmarkApp()
    app.mainloop()


if __name__ == "__main__":
    launch_app()
