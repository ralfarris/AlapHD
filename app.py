#!/usr/bin/env python3
"""AlapHD Desktop GUI — Lossless Stream-Copy Video Trimmer."""

from __future__ import annotations

import ctypes
import queue
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any

from video_engine import (
    FFMPEG_FALLBACKS,
    FFPROBE_FALLBACKS,
    SPEC_LABELS,
    TrimResult,
    VideoEngineError,
    extract_specs,
    find_tool,
    format_duration,
    probe_file,
    trim_video,
)

VIDEO_FILETYPES = [
    ("Video Files", "*.mp4 *.mkv *.mov *.avi *.webm *.m4v"),
    ("MP4 Files", "*.mp4"),
    ("All Files", "*.*"),
]

# Clean dark studio palette
BG_MAIN = "#16181d"
BG_CARD = "#1f2229"
BG_INPUT = "#121418"
BORDER = "#2d323c"
FG_PRIMARY = "#e6edf3"
FG_MUTED = "#9aa4b2"
ACCENT = "#2f81f7"
ACCENT_HOVER = "#4493f8"
SUCCESS = "#3fb950"
DANGER = "#f85149"


def _enable_windows_dpi_awareness() -> None:
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


class AlapHDApp(tk.Tk):
    """Main desktop window for AlapHD."""

    def __init__(self) -> None:
        super().__init__()
        self.title("AlapHD — Lossless Video Trimmer")
        self.geometry("880x680")
        self.minsize(760, 600)
        self.configure(bg=BG_MAIN)

        self._ui_queue: queue.Queue[tuple[str, Any]] = queue.Queue()
        self._is_busy = False
        self._last_output: Path | None = None

        self.ffmpeg_path = self._detect_tool("ffmpeg", FFMPEG_FALLBACKS)
        self.ffprobe_path = self._detect_tool("ffprobe", FFPROBE_FALLBACKS)

        self.input_var = tk.StringVar()
        self.output_var = tk.StringVar()
        self.start_var = tk.StringVar(value="00:00:00")
        self.end_var = tk.StringVar(value="")
        self.to_end_var = tk.BooleanVar(value=True)
        self.faststart_var = tk.BooleanVar(value=True)
        self.status_var = tk.StringVar(value="Siap. Pilih video sumber untuk memulai.")
        self.info_var = tk.StringVar(value="Belum ada video dipilih.")

        self._configure_styles()
        self._build_ui()
        self._refresh_tool_footer()
        self.after(100, self._poll_queue)

    @staticmethod
    def _detect_tool(name: str, fallbacks: list[str]) -> str | None:
        try:
            return find_tool(name, fallbacks)
        except VideoEngineError:
            return None

    def _configure_styles(self) -> None:
        style = ttk.Style(self)
        style.theme_use("clam")

        style.configure(".", background=BG_MAIN, foreground=FG_PRIMARY, font=("Segoe UI", 10))
        style.configure("Card.TFrame", background=BG_CARD, relief="flat")
        style.configure("Main.TFrame", background=BG_MAIN)

        style.configure("Title.TLabel", background=BG_MAIN, foreground=FG_PRIMARY, font=("Segoe UI", 16, "bold"))
        style.configure("Subtitle.TLabel", background=BG_MAIN, foreground=FG_MUTED, font=("Segoe UI", 9))
        style.configure("Section.TLabel", background=BG_CARD, foreground=FG_PRIMARY, font=("Segoe UI", 10, "bold"))
        style.configure("Field.TLabel", background=BG_CARD, foreground=FG_MUTED, font=("Segoe UI", 9))
        style.configure("Info.TLabel", background=BG_CARD, foreground=FG_PRIMARY, font=("Consolas", 9))
        style.configure("Status.TLabel", background=BG_MAIN, foreground=FG_MUTED, font=("Segoe UI", 9))

        style.configure(
            "TEntry",
            fieldbackground=BG_INPUT,
            foreground=FG_PRIMARY,
            insertcolor=FG_PRIMARY,
            bordercolor=BORDER,
            lightcolor=BORDER,
            darkcolor=BORDER,
            padding=6,
        )
        style.map("TEntry", fieldbackground=[("disabled", "#181b21")], foreground=[("disabled", "#5c6470")])

        style.configure(
            "TCheckbutton",
            background=BG_CARD,
            foreground=FG_PRIMARY,
            font=("Segoe UI", 9),
        )
        style.map("TCheckbutton", background=[("active", BG_CARD)])

        style.configure(
            "Secondary.TButton",
            background="#262b34",
            foreground=FG_PRIMARY,
            bordercolor=BORDER,
            padding=(12, 6),
        )
        style.map("Secondary.TButton", background=[("active", "#323844"), ("disabled", "#1b1e24")])

        style.configure(
            "Primary.TButton",
            background=ACCENT,
            foreground="#ffffff",
            bordercolor=ACCENT,
            font=("Segoe UI", 10, "bold"),
            padding=(16, 8),
        )
        style.map("Primary.TButton", background=[("active", ACCENT_HOVER), ("disabled", "#243b5a")])

        style.configure("TNotebook", background=BG_MAIN, borderwidth=0)
        style.configure("TNotebook.Tab", background=BG_CARD, foreground=FG_MUTED, padding=(14, 6))
        style.map("TNotebook.Tab", background=[("selected", "#2a2f3a")], foreground=[("selected", FG_PRIMARY)])

        style.configure(
            "Treeview",
            background=BG_CARD,
            fieldbackground=BG_CARD,
            foreground=FG_PRIMARY,
            bordercolor=BORDER,
            rowheight=24,
            font=("Segoe UI", 9),
        )
        style.configure(
            "Treeview.Heading",
            background="#262b34",
            foreground=FG_PRIMARY,
            font=("Segoe UI", 9, "bold"),
            relief="flat",
        )
        style.map("Treeview", background=[("selected", "#264f78")])

        style.configure("Horizontal.TProgressbar", troughcolor=BG_CARD, background=ACCENT, bordercolor=BORDER)

    def _build_ui(self) -> None:
        container = ttk.Frame(self, style="Main.TFrame", padding=18)
        container.pack(fill="both", expand=True)
        container.columnconfigure(0, weight=1)
        container.rowconfigure(4, weight=1)

        # 1. Header
        header = ttk.Frame(container, style="Main.TFrame")
        header.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        ttk.Label(header, text="AlapHD", style="Title.TLabel").pack(anchor="w")
        ttk.Label(
            header,
            text="Potong video tanpa re-encoding (stream copy) — resolusi, FPS, dan kualitas tetap 100% asli.",
            style="Subtitle.TLabel",
        ).pack(anchor="w", pady=(2, 0))

        # 2. File Card
        file_card = ttk.Frame(container, style="Card.TFrame", padding=14)
        file_card.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        file_card.columnconfigure(1, weight=1)

        ttk.Label(file_card, text="File Video", style="Section.TLabel").grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 8))

        ttk.Label(file_card, text="Video Sumber", style="Field.TLabel").grid(row=1, column=0, sticky="w", padx=(0, 10), pady=4)
        self.input_entry = ttk.Entry(file_card, textvariable=self.input_var)
        self.input_entry.grid(row=1, column=1, sticky="ew", pady=4)
        ttk.Button(file_card, text="Pilih Video...", style="Secondary.TButton", command=self._choose_input).grid(
            row=1, column=2, padx=(8, 0), pady=4
        )

        ttk.Label(file_card, text="File Output", style="Field.TLabel").grid(row=2, column=0, sticky="w", padx=(0, 10), pady=4)
        self.output_entry = ttk.Entry(file_card, textvariable=self.output_var)
        self.output_entry.grid(row=2, column=1, sticky="ew", pady=4)
        ttk.Button(file_card, text="Simpan Sebagai...", style="Secondary.TButton", command=self._choose_output).grid(
            row=2, column=2, padx=(8, 0), pady=4
        )

        ttk.Label(file_card, text="Info Sumber", style="Field.TLabel").grid(row=3, column=0, sticky="w", padx=(0, 10), pady=(8, 0))
        ttk.Label(file_card, textvariable=self.info_var, style="Info.TLabel").grid(
            row=3, column=1, columnspan=2, sticky="w", pady=(8, 0)
        )

        # 3. Trim Settings Card
        trim_card = ttk.Frame(container, style="Card.TFrame", padding=14)
        trim_card.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        trim_card.columnconfigure(3, weight=1)

        ttk.Label(trim_card, text="Pengaturan Potong", style="Section.TLabel").grid(
            row=0, column=0, columnspan=4, sticky="w", pady=(0, 8)
        )

        ttk.Label(trim_card, text="Mulai (detik / HH:MM:SS)", style="Field.TLabel").grid(row=1, column=0, sticky="w", padx=(0, 10))
        self.start_entry = ttk.Entry(trim_card, textvariable=self.start_var, width=16)
        self.start_entry.grid(row=1, column=1, sticky="w")

        ttk.Label(trim_card, text="Selesai", style="Field.TLabel").grid(row=1, column=2, sticky="w", padx=(20, 10))
        end_box = ttk.Frame(trim_card, style="Card.TFrame")
        end_box.grid(row=1, column=3, sticky="w")
        self.end_entry = ttk.Entry(end_box, textvariable=self.end_var, width=16, state="disabled")
        self.end_entry.pack(side="left")
        ttk.Checkbutton(
            end_box,
            text="Sampai akhir video",
            variable=self.to_end_var,
            command=self._toggle_end_entry,
        ).pack(side="left", padx=(10, 0))

        ttk.Checkbutton(
            trim_card,
            text="Optimasi Faststart (-movflags +faststart) — disarankan untuk TikTok & pemutar web",
            variable=self.faststart_var,
        ).grid(row=2, column=0, columnspan=4, sticky="w", pady=(10, 0))

        # 4. Actions & Progress
        action_bar = ttk.Frame(container, style="Main.TFrame")
        action_bar.grid(row=3, column=0, sticky="ew", pady=(0, 10))
        action_bar.columnconfigure(2, weight=1)

        self.run_btn = ttk.Button(action_bar, text="Potong Video (Lossless)", style="Primary.TButton", command=self._start_trim)
        self.run_btn.grid(row=0, column=0, sticky="w")

        self.open_dir_btn = ttk.Button(
            action_bar,
            text="Buka Folder Output",
            style="Secondary.TButton",
            state="disabled",
            command=self._open_output_folder,
        )
        self.open_dir_btn.grid(row=0, column=1, padx=(8, 12))

        status_box = ttk.Frame(action_bar, style="Main.TFrame")
        status_box.grid(row=0, column=2, sticky="ew")
        status_box.columnconfigure(0, weight=1)
        self.progress = ttk.Progressbar(status_box, mode="indeterminate")
        self.progress.grid(row=0, column=0, sticky="ew", pady=(0, 3))
        ttk.Label(status_box, textvariable=self.status_var, style="Status.TLabel").grid(row=1, column=0, sticky="w")

        # 5. Comparison & Log Tabs
        notebook = ttk.Notebook(container)
        notebook.grid(row=4, column=0, sticky="nsew")

        spec_tab = ttk.Frame(notebook, style="Card.TFrame", padding=8)
        spec_tab.columnconfigure(0, weight=1)
        spec_tab.rowconfigure(0, weight=1)
        notebook.add(spec_tab, text="Perbandingan Spesifikasi")

        self.tree = ttk.Treeview(spec_tab, columns=("spec", "orig", "out"), show="headings")
        self.tree.heading("spec", text="Spesifikasi")
        self.tree.heading("orig", text="Video Asli")
        self.tree.heading("out", text="Video Output")
        self.tree.column("spec", width=180, anchor="w")
        self.tree.column("orig", width=310, anchor="w")
        self.tree.column("out", width=310, anchor="w")

        tree_scroll = ttk.Scrollbar(spec_tab, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=tree_scroll.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        tree_scroll.grid(row=0, column=1, sticky="ns")

        log_tab = ttk.Frame(notebook, style="Card.TFrame", padding=8)
        log_tab.columnconfigure(0, weight=1)
        log_tab.rowconfigure(0, weight=1)
        notebook.add(log_tab, text="Log & Catatan Teknis")

        self.log_text = tk.Text(
            log_tab,
            bg=BG_INPUT,
            fg=FG_PRIMARY,
            insertbackground=FG_PRIMARY,
            relief="flat",
            font=("Consolas", 9),
            wrap="word",
            state="disabled",
        )
        log_scroll = ttk.Scrollbar(log_tab, orient="vertical", command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=log_scroll.set)
        self.log_text.grid(row=0, column=0, sticky="nsew")
        log_scroll.grid(row=0, column=1, sticky="ns")

        # 6. Footer (Tool paths)
        footer = ttk.Frame(container, style="Main.TFrame")
        footer.grid(row=5, column=0, sticky="ew", pady=(8, 0))
        footer.columnconfigure(0, weight=1)

        self.tool_status_label = tk.Label(footer, bg=BG_MAIN, fg=FG_MUTED, font=("Segoe UI", 8), anchor="w")
        self.tool_status_label.grid(row=0, column=0, sticky="w")
        ttk.Button(footer, text="Atur FFmpeg", style="Secondary.TButton", command=lambda: self._pick_tool("ffmpeg")).grid(
            row=0, column=1, padx=(6, 0)
        )
        ttk.Button(footer, text="Atur FFprobe", style="Secondary.TButton", command=lambda: self._pick_tool("ffprobe")).grid(
            row=0, column=2, padx=(6, 0)
        )

    def _refresh_tool_footer(self) -> None:
        ff_ok = "OK" if self.ffmpeg_path else "TIDAK DITEMUKAN"
        fp_ok = "OK" if self.ffprobe_path else "TIDAK DITEMUKAN"
        self.tool_status_label.configure(
            text=f"FFmpeg: {ff_ok} | FFprobe: {fp_ok}",
            fg=FG_MUTED if (self.ffmpeg_path and self.ffprobe_path) else DANGER,
        )

    def _pick_tool(self, tool_name: str) -> None:
        selected = filedialog.askopenfilename(
            title=f"Pilih executable {tool_name}",
            filetypes=[("Executable", "*.exe"), ("All Files", "*.*")],
        )
        if not selected:
            return
        if tool_name == "ffmpeg":
            self.ffmpeg_path = selected
        else:
            self.ffprobe_path = selected
        self._refresh_tool_footer()

    def _toggle_end_entry(self) -> None:
        if self.to_end_var.get():
            self.end_entry.configure(state="disabled")
        else:
            self.end_entry.configure(state="normal")

    def _choose_input(self) -> None:
        selected = filedialog.askopenfilename(title="Pilih Video Sumber", filetypes=VIDEO_FILETYPES)
        if not selected:
            return
        src = Path(selected)
        self.input_var.set(str(src))

        suggested = src.with_name(f"{src.stem}_trimmed{src.suffix}")
        self.output_var.set(str(suggested))
        self._probe_input_async(src)

    def _choose_output(self) -> None:
        current_out = Path(self.output_var.get()) if self.output_var.get().strip() else None
        initial_dir = str(current_out.parent) if current_out else None
        initial_file = current_out.name if current_out else "output_trimmed.mp4"
        selected = filedialog.asksaveasfilename(
            title="Simpan Video Output",
            initialdir=initial_dir,
            initialfile=initial_file,
            defaultextension=".mp4",
            filetypes=VIDEO_FILETYPES,
        )
        if selected:
            self.output_var.set(selected)

    def _probe_input_async(self, src: Path) -> None:
        if not self.ffprobe_path:
            self.info_var.set("FFprobe tidak ditemukan — tidak dapat membaca info video.")
            return
        self.info_var.set("Membaca metadata video...")

        def worker() -> None:
            try:
                data = probe_file(self.ffprobe_path or "", src)
                specs = extract_specs(data)
                self._ui_queue.put(("probe_ok", specs))
            except Exception as exc:
                self._ui_queue.put(("probe_err", str(exc)))

        threading.Thread(target=worker, daemon=True).start()

    def _append_log(self, text: str) -> None:
        self.log_text.configure(state="normal")
        self.log_text.insert("end", text + "\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _clear_log(self) -> None:
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")

    def _start_trim(self) -> None:
        if self._is_busy:
            return
        if not self.ffmpeg_path or not self.ffprobe_path:
            messagebox.showerror(
                "FFmpeg / FFprobe Tidak Ditemukan",
                "Pastikan FFmpeg dan FFprobe tersedia di PATH atau pilih lokasinya melalui tombol di kanan bawah.",
            )
            return

        input_str = self.input_var.get().strip()
        output_str = self.output_var.get().strip()
        start_str = self.start_var.get().strip()
        end_str = None if self.to_end_var.get() else self.end_var.get().strip()

        if not input_str or not output_str:
            messagebox.showwarning("Input Belum Lengkap", "Pilih video sumber dan tentukan lokasi file output.")
            return

        self._set_busy(True, "Memproses stream copy...")
        self._clear_log()
        self._append_log(f"Input : {input_str}")
        self._append_log(f"Output: {output_str}")
        self._append_log(f"Mulai : {start_str} | Selesai: {end_str or 'akhir video'}")

        ffmpeg_bin = self.ffmpeg_path
        ffprobe_bin = self.ffprobe_path
        faststart = self.faststart_var.get()

        def worker() -> None:
            try:
                result = trim_video(
                    ffmpeg_path=ffmpeg_bin,
                    ffprobe_path=ffprobe_bin,
                    input_path=input_str,
                    output_path=output_str,
                    start_time=start_str,
                    end_time=end_str,
                    faststart=faststart,
                )
                self._ui_queue.put(("trim_ok", result))
            except Exception as exc:
                self._ui_queue.put(("trim_err", str(exc)))

        threading.Thread(target=worker, daemon=True).start()

    def _set_busy(self, busy: bool, status: str) -> None:
        self._is_busy = busy
        self.status_var.set(status)
        self.run_btn.configure(state="disabled" if busy else "normal")
        if busy:
            self.progress.start(12)
        else:
            self.progress.stop()

    def _populate_comparison(self, orig: dict[str, Any], out: dict[str, Any]) -> None:
        for item in self.tree.get_children():
            self.tree.delete(item)
        for key, label in SPEC_LABELS:
            self.tree.insert("", "end", values=(label, str(orig.get(key, "N/A")), str(out.get(key, "N/A"))))

    def _poll_queue(self) -> None:
        try:
            while True:
                kind, payload = self._ui_queue.get_nowait()
                if kind == "probe_ok":
                    specs = payload
                    dur = format_duration(specs["duration_sec"]) if specs["duration_sec"] else "N/A"
                    size_mb = specs["file_size_bytes"] / (1024 * 1024)
                    self.info_var.set(
                        f"{specs['video_resolution']} | {specs['video_frame_rate']} | "
                        f"Durasi {dur} | {size_mb:.2f} MB"
                    )
                elif kind == "probe_err":
                    self.info_var.set(f"Gagal membaca metadata: {payload}")
                elif kind == "trim_ok":
                    result: TrimResult = payload
                    self._set_busy(False, f"Selesai dalam {result.elapsed_sec:.2f} detik.")
                    self._last_output = result.output_path
                    self.open_dir_btn.configure(state="normal")
                    self._populate_comparison(result.orig_specs, result.out_specs)
                    self._append_log("\nPerintah FFmpeg:")
                    self._append_log(" ".join(result.command))
                    self._append_log(f"\nSelesai dalam {result.elapsed_sec:.2f} detik.")
                    self._append_log(
                        "Catatan GOP/Keyframe: Stream copy tanpa re-encode memotong mulai dari keyframe terdekat "
                        "sebelum waktu mulai yang diminta."
                    )
                elif kind == "trim_err":
                    self._set_busy(False, "Gagal memproses video.")
                    self._append_log(f"\nERROR:\n{payload}")
                    messagebox.showerror("Gagal Memproses Video", str(payload))
        except queue.Empty:
            pass
        finally:
            self.after(100, self._poll_queue)

    def _open_output_folder(self) -> None:
        if not self._last_output or not self._last_output.exists():
            return
        if sys.platform == "win32":
            subprocess.Popen(["explorer", "/select,", str(self._last_output)])
        else:
            subprocess.Popen(["xdg-open", str(self._last_output.parent)])


def main() -> None:
    _enable_windows_dpi_awareness()
    app = AlapHDApp()
    app.mainloop()


if __name__ == "__main__":
    main()
