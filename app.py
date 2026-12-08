#!/usr/bin/env python3
"""AlapHD Desktop GUI — Multi-page, calm lossless video trimmer."""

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

try:
    from PIL import Image, ImageDraw, ImageTk
except ImportError:  # pragma: no cover
    Image = ImageDraw = ImageTk = None  # type: ignore[assignment]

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

# Soft, low-contrast slate & muted sage-teal palette
BG_MAIN = "#1c2127"
BG_CARD = "#232931"
BG_SUBTLE = "#28303a"
BG_INPUT = "#181d22"
BORDER_SOFT = "#313a45"

FG_PRIMARY = "#dce3ea"
FG_SECONDARY = "#a6b1bd"
FG_MUTED = "#7e8a97"

ACCENT = "#488688"        # muted sage-teal
ACCENT_HOVER = "#54989a"
ACCENT_DISABLED = "#324c4e"
BTN_SOFT = "#2d3540"
BTN_SOFT_HOVER = "#37414e"

STATUS_OK = "#6fa887"     # soft sage green
STATUS_WARN = "#cca074"   # soft warm sand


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


class CircleToggle(tk.Frame):
    """Anti-aliased circular radio-style toggle (outer ring + black center when active)."""

    def __init__(
        self,
        parent: tk.Widget,
        text: str,
        variable: tk.BooleanVar,
        command: Any = None,
        dpi_scale: float = 1.0,
    ) -> None:
        super().__init__(parent, bg=BG_CARD, cursor="hand2")
        self._var = variable
        self._command = command
        self._size = max(14, int(14 * dpi_scale))
        self._img_on = self._render_circle_image(True)
        self._img_off = self._render_circle_image(False)

        self._canvas = tk.Canvas(
            self,
            width=self._size,
            height=self._size,
            bg=BG_CARD,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        self._canvas.pack(side="left")

        self._label = tk.Label(
            self,
            text=text,
            bg=BG_CARD,
            fg=FG_SECONDARY,
            font=("Segoe UI", 9),
            cursor="hand2",
        )
        self._label.pack(side="left", padx=(6, 0))

        for widget in (self, self._canvas, self._label):
            widget.bind("<Button-1>", self._on_click)
        self._var.trace_add("write", lambda *_: self._redraw())
        self._redraw()

    def _render_circle_image(self, checked: bool) -> Any:
        if Image is None or ImageDraw is None or ImageTk is None:
            return None
        scale = 6
        s = self._size * scale
        img = Image.new("RGBA", (s, s), BG_CARD)
        draw = ImageDraw.Draw(img)

        pad = 1 * scale
        if checked:
            # Outer ring -> light inner gap -> black center dot
            draw.ellipse([pad, pad, s - pad - 1, s - pad - 1], fill=ACCENT_HOVER)
            gap_pad = int(s * 0.16)
            draw.ellipse([gap_pad, gap_pad, s - gap_pad - 1, s - gap_pad - 1], fill="#dce3ea")
            dot_pad = int(s * 0.30)
            draw.ellipse([dot_pad, dot_pad, s - dot_pad - 1, s - dot_pad - 1], fill="#0d1014")
        else:
            draw.ellipse([pad, pad, s - pad - 1, s - pad - 1], fill=FG_MUTED)
            inner_pad = int(s * 0.12)
            draw.ellipse([inner_pad, inner_pad, s - inner_pad - 1, s - inner_pad - 1], fill=BG_INPUT)

        downsampled = img.resize((self._size, self._size), Image.Resampling.LANCZOS)
        return ImageTk.PhotoImage(downsampled)

    def _on_click(self, _event: Any = None) -> None:
        self._var.set(not self._var.get())
        if self._command:
            self._command()

    def _redraw(self) -> None:
        self._canvas.delete("all")
        checked = self._var.get()
        img = self._img_on if checked else self._img_off
        if img is not None:
            self._canvas.create_image(0, 0, anchor="nw", image=img)
        else:
            s = self._size
            pad = 2
            if checked:
                self._canvas.create_oval(pad, pad, s - pad, s - pad, outline=ACCENT_HOVER, width=2, fill="#dce3ea")
                inner_pad = max(4, int(s * 0.30))
                self._canvas.create_oval(
                    inner_pad, inner_pad, s - inner_pad, s - inner_pad, outline="#0d1014", fill="#0d1014"
                )
            else:
                self._canvas.create_oval(pad, pad, s - pad, s - pad, outline=FG_MUTED, width=1.5, fill=BG_INPUT)

        self._label.configure(fg=FG_PRIMARY if checked else FG_SECONDARY)


class HelpTrigger(tk.Frame):
    """Anti-aliased circular '?' icon with a 'Bantuan' label."""

    def __init__(
        self,
        parent: tk.Widget,
        command: Any,
        dpi_scale: float = 1.0,
    ) -> None:
        super().__init__(parent, bg=BG_MAIN, cursor="hand2")
        self._command = command
        self._size = max(16, int(15 * dpi_scale))
        self._img_normal = self._render_icon(hovered=False)
        self._img_hover = self._render_icon(hovered=True)

        self._canvas = tk.Canvas(
            self,
            width=self._size,
            height=self._size,
            bg=BG_MAIN,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        self._canvas.pack(side="left")

        self._label = tk.Label(
            self,
            text="?",
            bg=BG_MAIN,
            fg=FG_MUTED,
            font=("Segoe UI", 8, "bold"),
            cursor="hand2",
        )
        if self._img_normal is not None:
            self._canvas.create_image(0, 0, anchor="nw", image=self._img_normal)
            self._label.destroy()
        else:
            self._canvas.create_oval(2, 2, self._size - 2, self._size - 2, outline=FG_MUTED, width=1.4)
            self._canvas.create_text(
                self._size // 2, self._size // 2, text="?", fill=FG_MUTED, font=("Segoe UI", 8, "bold")
            )

        self._text = tk.Label(
            self,
            text="Bantuan",
            bg=BG_MAIN,
            fg=FG_MUTED,
            font=("Segoe UI", 8),
            cursor="hand2",
        )
        self._text.pack(side="left", padx=(5, 0))

        for widget in (self, self._canvas, self._text):
            widget.bind("<Button-1>", lambda _e: self._command())
            widget.bind("<Enter>", lambda _e: self._set_hover(True))
            widget.bind("<Leave>", lambda _e: self._set_hover(False))

    def _render_icon(self, hovered: bool) -> Any:
        if Image is None or ImageDraw is None or ImageTk is None:
            return None
        scale = 6
        s = self._size * scale
        img = Image.new("RGBA", (s, s), BG_MAIN)
        draw = ImageDraw.Draw(img)

        ring_color = ACCENT_HOVER if hovered else FG_MUTED
        fg_color = FG_PRIMARY if hovered else FG_SECONDARY
        pad = 1 * scale
        draw.ellipse([pad, pad, s - pad - 1, s - pad - 1], outline=ring_color, width=int(1.4 * scale))

        # Draw crisp '?' vector inside circle
        cx = s / 2
        stroke = max(2, int(1.4 * scale))
        arc_box = [cx - s * 0.17, s * 0.22, cx + s * 0.17, s * 0.50]
        draw.arc(arc_box, start=190, end=30, fill=fg_color, width=stroke)
        draw.line([(cx + s * 0.15, s * 0.39), (cx, s * 0.56)], fill=fg_color, width=stroke)
        draw.line([(cx, s * 0.56), (cx, s * 0.63)], fill=fg_color, width=stroke)
        dot_r = max(2, int(0.9 * scale))
        dot_y = s * 0.74
        draw.ellipse([cx - dot_r, dot_y - dot_r, cx + dot_r, dot_y + dot_r], fill=fg_color)

        downsampled = img.resize((self._size, self._size), Image.Resampling.LANCZOS)
        return ImageTk.PhotoImage(downsampled)

    def _set_hover(self, hovered: bool) -> None:
        self._text.configure(fg=FG_PRIMARY if hovered else FG_MUTED)
        if self._img_normal is not None and self._img_hover is not None:
            self._canvas.delete("all")
            self._canvas.create_image(0, 0, anchor="nw", image=self._img_hover if hovered else self._img_normal)


class AlapHDApp(tk.Tk):
    """Main desktop window for AlapHD with separated navigation pages."""

    def __init__(self) -> None:
        super().__init__()
        self.title("AlapHD")

        dpi_scale = max(1.0, self.winfo_fpixels("1i") / 96.0)
        win_w = min(int(840 * dpi_scale), int(self.winfo_screenwidth() * 0.92))
        win_h = min(int(520 * dpi_scale), int(self.winfo_screenheight() * 0.90))
        min_w = min(int(720 * dpi_scale), win_w)
        min_h = min(int(470 * dpi_scale), win_h)

        self.geometry(f"{win_w}x{win_h}")
        self.minsize(min_w, min_h)
        self.configure(bg=BG_MAIN)
        self._dpi_scale = dpi_scale

        self._ui_queue: queue.Queue[tuple[str, Any]] = queue.Queue()
        self._is_busy = False
        self._last_output: Path | None = None
        self._help_window: tk.Toplevel | None = None
        self._pages: dict[str, tk.Frame] = {}
        self._nav_buttons: dict[str, tk.Button] = {}
        self._active_page = "trim"

        self.ffmpeg_path = self._detect_tool("ffmpeg", FFMPEG_FALLBACKS)
        self.ffprobe_path = self._detect_tool("ffprobe", FFPROBE_FALLBACKS)

        self.input_var = tk.StringVar()
        self.output_var = tk.StringVar()
        self.start_var = tk.StringVar(value="00:00:00")
        self.end_var = tk.StringVar(value="")
        self.to_end_var = tk.BooleanVar(value=True)
        self.status_var = tk.StringVar(value="Pilih video untuk memulai.")
        self.info_var = tk.StringVar(value="Belum ada video yang dipilih")

        self._summary_labels: dict[str, tuple[tk.Label, tk.Label]] = {}

        self._configure_styles()
        self._build_ui()
        self._refresh_tool_footer()
        self.show_page("trim")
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
        style.configure("Main.TFrame", background=BG_MAIN)
        style.configure("Card.TFrame", background=BG_CARD)

        style.configure(
            "Soft.TEntry",
            fieldbackground=BG_INPUT,
            foreground=FG_PRIMARY,
            insertcolor=FG_PRIMARY,
            bordercolor=BORDER_SOFT,
            lightcolor=BORDER_SOFT,
            darkcolor=BORDER_SOFT,
            padding=(10, 7),
        )
        style.map(
            "Soft.TEntry",
            fieldbackground=[("disabled", "#1e232a")],
            foreground=[("disabled", FG_MUTED)],
            bordercolor=[("focus", ACCENT)],
        )

        style.configure(
            "Soft.TCheckbutton",
            background=BG_CARD,
            foreground=FG_SECONDARY,
            font=("Segoe UI", 9),
        )
        style.map(
            "Soft.TCheckbutton",
            background=[("active", BG_CARD)],
            foreground=[("active", FG_PRIMARY)],
        )

        style.configure(
            "Soft.TNotebook",
            background=BG_MAIN,
            borderwidth=0,
            tabmargins=(0, 0, 0, 6),
        )
        style.configure(
            "Soft.TNotebook.Tab",
            background=BG_MAIN,
            foreground=FG_MUTED,
            padding=(14, 7),
            borderwidth=0,
            font=("Segoe UI", 9),
        )
        style.map(
            "Soft.TNotebook.Tab",
            background=[("selected", BG_CARD), ("active", BG_SUBTLE)],
            foreground=[("selected", FG_PRIMARY), ("active", FG_SECONDARY)],
        )

        style.configure(
            "Soft.Treeview",
            background=BG_CARD,
            fieldbackground=BG_CARD,
            foreground=FG_SECONDARY,
            borderwidth=0,
            rowheight=28,
            font=("Segoe UI", 9),
        )
        style.configure(
            "Soft.Treeview.Heading",
            background=BG_SUBTLE,
            foreground=FG_PRIMARY,
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            padding=(8, 6),
        )
        style.map("Soft.Treeview", background=[("selected", BG_SUBTLE)], foreground=[("selected", FG_PRIMARY)])

        style.configure(
            "Soft.Horizontal.TProgressbar",
            troughcolor=BG_INPUT,
            background=ACCENT,
            bordercolor=BG_INPUT,
            lightcolor=ACCENT,
            darkcolor=ACCENT,
            thickness=6,
        )

    def _make_card(self, parent: tk.Widget) -> tk.Frame:
        return tk.Frame(
            parent,
            bg=BG_CARD,
            highlightthickness=1,
            highlightbackground=BORDER_SOFT,
            padx=18,
            pady=14,
        )

    def _make_button(
        self,
        parent: tk.Widget,
        text: str,
        command: Any,
        primary: bool = False,
        state: str = "normal",
    ) -> tk.Button:
        bg = ACCENT if primary else BTN_SOFT
        hover = ACCENT_HOVER if primary else BTN_SOFT_HOVER
        fg = "#eef4f4" if primary else FG_PRIMARY
        font = ("Segoe UI", 10, "bold") if primary else ("Segoe UI", 9)
        padx = 20 if primary else 14
        pady = 9 if primary else 6

        btn = tk.Button(
            parent,
            text=text,
            command=command,
            bg=bg,
            fg=fg,
            activebackground=hover,
            activeforeground=fg,
            disabledforeground=FG_MUTED,
            relief="flat",
            bd=0,
            cursor="hand2" if state == "normal" else "arrow",
            font=font,
            padx=padx,
            pady=pady,
            state=state,
        )
        btn.bind("<Enter>", lambda _e: btn.configure(bg=hover) if btn["state"] == "normal" else None)
        btn.bind("<Leave>", lambda _e: btn.configure(bg=bg) if btn["state"] == "normal" else None)
        return btn

    def _build_ui(self) -> None:
        container = tk.Frame(self, bg=BG_MAIN, padx=24, pady=18)
        container.pack(fill="both", expand=True)
        container.columnconfigure(0, weight=1)
        container.rowconfigure(1, weight=1)

        # Top Bar: Brand + Segmented Page Switcher
        top_bar = tk.Frame(container, bg=BG_MAIN)
        top_bar.grid(row=0, column=0, sticky="ew", pady=(0, 16))
        top_bar.columnconfigure(0, weight=1)

        brand_box = tk.Frame(top_bar, bg=BG_MAIN)
        brand_box.grid(row=0, column=0, sticky="w")
        tk.Label(brand_box, text="AlapHD", bg=BG_MAIN, fg=FG_PRIMARY, font=("Segoe UI", 18, "bold")).pack(anchor="w")
        tk.Label(
            brand_box,
            text="Potong video tanpa menurunkan kualitas aslinya.",
            bg=BG_MAIN,
            fg=FG_MUTED,
            font=("Segoe UI", 9),
        ).pack(anchor="w", pady=(1, 0))

        nav_pill = tk.Frame(top_bar, bg=BG_SUBTLE, highlightthickness=1, highlightbackground=BORDER_SOFT, padx=4, pady=4)
        nav_pill.grid(row=0, column=1, sticky="e")

        for page_id, label in (("trim", "Potong Video"), ("results", "Hasil & Detail")):
            btn = tk.Button(
                nav_pill,
                text=label,
                command=lambda pid=page_id: self.show_page(pid),
                relief="flat",
                bd=0,
                cursor="hand2",
                font=("Segoe UI", 9, "bold"),
                padx=14,
                pady=6,
            )
            btn.pack(side="left", padx=2)
            self._nav_buttons[page_id] = btn

        # Page Stack
        page_host = tk.Frame(container, bg=BG_MAIN)
        page_host.grid(row=1, column=0, sticky="nsew")
        page_host.columnconfigure(0, weight=1)
        page_host.rowconfigure(0, weight=1)

        self._pages["trim"] = self._build_trim_page(page_host)
        self._pages["results"] = self._build_results_page(page_host)
        for frame in self._pages.values():
            frame.grid(row=0, column=0, sticky="nsew")

        # Footer
        footer = tk.Frame(container, bg=BG_MAIN)
        footer.grid(row=2, column=0, sticky="ew", pady=(14, 0))
        footer.columnconfigure(0, weight=1)

        footer_left = tk.Frame(footer, bg=BG_MAIN)
        footer_left.grid(row=0, column=0, sticky="w")
        self.tool_status_label = tk.Label(footer_left, bg=BG_MAIN, fg=FG_MUTED, font=("Segoe UI", 8), anchor="w")
        self.tool_status_label.pack(side="left")
        HelpTrigger(footer_left, command=self._open_help_dialog, dpi_scale=self._dpi_scale).pack(
            side="left", padx=(12, 0)
        )

        self._make_button(footer, "Lokasi FFmpeg", lambda: self._pick_tool("ffmpeg")).grid(row=0, column=1, padx=(6, 0))
        self._make_button(footer, "Lokasi FFprobe", lambda: self._pick_tool("ffprobe")).grid(row=0, column=2, padx=(6, 0))

    def _build_trim_page(self, parent: tk.Widget) -> tk.Frame:
        page = tk.Frame(parent, bg=BG_MAIN)
        page.columnconfigure(0, weight=1)

        # Card 1 — Pilih Video
        file_card = self._make_card(page)
        file_card.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        file_card.columnconfigure(1, weight=1)

        tk.Label(file_card, text="1. Pilih Video", bg=BG_CARD, fg=FG_PRIMARY, font=("Segoe UI", 10, "bold")).grid(
            row=0, column=0, columnspan=3, sticky="w", pady=(0, 10)
        )

        tk.Label(file_card, text="Video Sumber", bg=BG_CARD, fg=FG_SECONDARY, font=("Segoe UI", 9)).grid(
            row=1, column=0, sticky="w", padx=(0, 12), pady=4
        )
        ttk.Entry(file_card, textvariable=self.input_var, style="Soft.TEntry").grid(row=1, column=1, sticky="ew", pady=4)
        self._make_button(file_card, "Pilih File...", self._choose_input).grid(row=1, column=2, padx=(10, 0), pady=4)

        tk.Label(file_card, text="Simpan Hasil", bg=BG_CARD, fg=FG_SECONDARY, font=("Segoe UI", 9)).grid(
            row=2, column=0, sticky="w", padx=(0, 12), pady=4
        )
        ttk.Entry(file_card, textvariable=self.output_var, style="Soft.TEntry").grid(row=2, column=1, sticky="ew", pady=4)
        self._make_button(file_card, "Ubah Lokasi...", self._choose_output).grid(row=2, column=2, padx=(10, 0), pady=4)

        info_pill = tk.Frame(file_card, bg=BG_SUBTLE, padx=12, pady=8)
        info_pill.grid(row=3, column=0, columnspan=3, sticky="ew", pady=(10, 0))
        tk.Label(info_pill, textvariable=self.info_var, bg=BG_SUBTLE, fg=FG_SECONDARY, font=("Segoe UI", 9)).pack(anchor="w")

        # Card 2 — Atur Bagian Video
        trim_card = self._make_card(page)
        trim_card.grid(row=1, column=0, sticky="ew", pady=(0, 14))
        trim_card.columnconfigure(3, weight=1)

        tk.Label(trim_card, text="2. Potong video (bila diperlukan)", bg=BG_CARD, fg=FG_PRIMARY, font=("Segoe UI", 10, "bold")).grid(
            row=0, column=0, columnspan=4, sticky="w", pady=(0, 10)
        )

        tk.Label(trim_card, text="Mulai dari", bg=BG_CARD, fg=FG_SECONDARY, font=("Segoe UI", 9)).grid(
            row=1, column=0, sticky="w", padx=(0, 10)
        )
        ttk.Entry(trim_card, textvariable=self.start_var, width=15, style="Soft.TEntry").grid(row=1, column=1, sticky="w")

        tk.Label(trim_card, text="Sampai", bg=BG_CARD, fg=FG_SECONDARY, font=("Segoe UI", 9)).grid(
            row=1, column=2, sticky="w", padx=(22, 10)
        )
        end_box = tk.Frame(trim_card, bg=BG_CARD)
        end_box.grid(row=1, column=3, sticky="w")
        self.end_entry = ttk.Entry(end_box, textvariable=self.end_var, width=15, state="disabled", style="Soft.TEntry")
        self.end_entry.pack(side="left")
        CircleToggle(
            end_box,
            text="Sampai akhir video",
            variable=self.to_end_var,
            command=self._toggle_end_entry,
            dpi_scale=self._dpi_scale,
        ).pack(side="left", padx=(12, 0))

        tk.Label(
            trim_card,
            text="Format waktu: detik (contoh: 90 atau 1.57) atau HH:MM:SS (contoh: 00:01:57)",
            bg=BG_CARD,
            fg=FG_MUTED,
            font=("Segoe UI", 8),
        ).grid(row=2, column=0, columnspan=4, sticky="w", pady=(8, 0))

        # Action Row
        action_row = tk.Frame(page, bg=BG_MAIN)
        action_row.grid(row=2, column=0, sticky="ew", pady=(0, 12))
        action_row.columnconfigure(2, weight=1)

        self.run_btn = self._make_button(action_row, "Potong Video", self._start_trim, primary=True)
        self.run_btn.grid(row=0, column=0, sticky="w")

        self.open_dir_btn = self._make_button(
            action_row,
            "Buka Folder Hasil",
            self._open_output_folder,
            primary=False,
            state="disabled",
        )
        self.open_dir_btn.grid(row=0, column=1, padx=(10, 16))

        status_box = tk.Frame(action_row, bg=BG_MAIN)
        status_box.grid(row=0, column=2, sticky="ew")
        status_box.columnconfigure(0, weight=1)
        self.progress = ttk.Progressbar(status_box, mode="indeterminate", style="Soft.Horizontal.TProgressbar")
        self.progress.grid(row=0, column=0, sticky="ew", pady=(0, 4))
        self.status_label = tk.Label(
            status_box,
            textvariable=self.status_var,
            bg=BG_MAIN,
            fg=FG_MUTED,
            font=("Segoe UI", 9),
            anchor="w",
            justify="left",
            wraplength=int(320 * self._dpi_scale),
        )
        self.status_label.grid(row=1, column=0, sticky="ew")
        status_box.bind(
            "<Configure>",
            lambda e: self.status_label.configure(wraplength=max(160, e.width - 8)),
        )

        return page

    def _build_results_page(self, parent: tk.Widget) -> tk.Frame:
        page = tk.Frame(parent, bg=BG_MAIN)
        page.columnconfigure(0, weight=1)
        page.rowconfigure(0, weight=1)

        notebook = ttk.Notebook(page, style="Soft.TNotebook")
        notebook.grid(row=0, column=0, sticky="nsew")

        # Tab 1: Ringkasan Hasil
        summary_tab = tk.Frame(notebook, bg=BG_CARD, highlightthickness=1, highlightbackground=BORDER_SOFT, padx=20, pady=16)
        summary_tab.columnconfigure(1, weight=1)
        summary_tab.columnconfigure(2, weight=1)
        notebook.add(summary_tab, text="Ringkasan Hasil")

        tk.Label(summary_tab, text="", bg=BG_CARD).grid(row=0, column=0, sticky="w", pady=(0, 10))
        tk.Label(summary_tab, text="Video Asli", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 9, "bold")).grid(
            row=0, column=1, sticky="w", pady=(0, 10)
        )
        tk.Label(summary_tab, text="Hasil Potongan", bg=BG_CARD, fg=STATUS_OK, font=("Segoe UI", 9, "bold")).grid(
            row=0, column=2, sticky="w", pady=(0, 10)
        )

        summary_rows = [
            ("res", "Resolusi"),
            ("fps", "Frame Rate"),
            ("dur", "Durasi"),
            ("size", "Ukuran File"),
            ("codec", "Format Video"),
        ]
        for idx, (key, title) in enumerate(summary_rows, start=1):
            tk.Label(summary_tab, text=title, bg=BG_CARD, fg=FG_SECONDARY, font=("Segoe UI", 9)).grid(
                row=idx, column=0, sticky="w", padx=(0, 28), pady=7
            )
            lbl_orig = tk.Label(summary_tab, text="—", bg=BG_CARD, fg=FG_PRIMARY, font=("Segoe UI", 9))
            lbl_orig.grid(row=idx, column=1, sticky="w", pady=7)
            lbl_out = tk.Label(summary_tab, text="—", bg=BG_CARD, fg=FG_PRIMARY, font=("Segoe UI", 9))
            lbl_out.grid(row=idx, column=2, sticky="w", pady=7)
            self._summary_labels[key] = (lbl_orig, lbl_out)

        self.quality_badge = tk.Label(
            summary_tab,
            text="Belum ada proses pemotongan yang dijalankan.",
            bg=BG_SUBTLE,
            fg=FG_SECONDARY,
            font=("Segoe UI", 9),
            padx=12,
            pady=10,
            anchor="w",
        )
        self.quality_badge.grid(row=len(summary_rows) + 1, column=0, columnspan=3, sticky="ew", pady=(16, 0))

        # Tab 2: Detail Teknis
        detail_tab = tk.Frame(notebook, bg=BG_CARD, highlightthickness=1, highlightbackground=BORDER_SOFT, padx=12, pady=12)
        detail_tab.columnconfigure(0, weight=1)
        detail_tab.rowconfigure(0, weight=1)
        notebook.add(detail_tab, text="Detail Teknis")

        self.tree = ttk.Treeview(detail_tab, columns=("spec", "orig", "out"), show="headings", style="Soft.Treeview")
        self.tree.heading("spec", text="Spesifikasi")
        self.tree.heading("orig", text="Video Asli")
        self.tree.heading("out", text="Hasil Potongan")
        self.tree.column("spec", width=170, anchor="w")
        self.tree.column("orig", width=290, anchor="w")
        self.tree.column("out", width=290, anchor="w")

        tree_scroll = ttk.Scrollbar(detail_tab, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=tree_scroll.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        tree_scroll.grid(row=0, column=1, sticky="ns")

        # Tab 3: Log Proses
        log_tab = tk.Frame(notebook, bg=BG_CARD, highlightthickness=1, highlightbackground=BORDER_SOFT, padx=12, pady=12)
        log_tab.columnconfigure(0, weight=1)
        log_tab.rowconfigure(0, weight=1)
        notebook.add(log_tab, text="Log Proses")

        self.log_text = tk.Text(
            log_tab,
            bg=BG_INPUT,
            fg=FG_SECONDARY,
            insertbackground=FG_PRIMARY,
            relief="flat",
            font=("Consolas", 9),
            wrap="word",
            padx=12,
            pady=12,
            state="disabled",
        )
        log_scroll = ttk.Scrollbar(log_tab, orient="vertical", command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=log_scroll.set)
        self.log_text.grid(row=0, column=0, sticky="nsew")
        log_scroll.grid(row=0, column=1, sticky="ns")

        return page

    def show_page(self, page_id: str) -> None:
        if page_id not in self._pages:
            return
        self._active_page = page_id
        self._pages[page_id].tkraise()
        for pid, btn in self._nav_buttons.items():
            is_active = pid == page_id
            btn.configure(
                bg=ACCENT if is_active else BG_SUBTLE,
                fg="#eef4f4" if is_active else FG_MUTED,
                activebackground=ACCENT_HOVER if is_active else BTN_SOFT_HOVER,
                activeforeground="#eef4f4" if is_active else FG_PRIMARY,
            )

    def _refresh_tool_footer(self) -> None:
        if self.ffmpeg_path and self.ffprobe_path:
            self.tool_status_label.configure(text="Mesin video siap (FFmpeg & FFprobe terdeteksi)", fg=STATUS_OK)
        else:
            missing = [n for n, p in (("FFmpeg", self.ffmpeg_path), ("FFprobe", self.ffprobe_path)) if not p]
            self.tool_status_label.configure(
                text=f"Komponen belum ditemukan: {', '.join(missing)} — pilih manual di kanan.",
                fg=STATUS_WARN,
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
        self.end_entry.configure(state="disabled" if self.to_end_var.get() else "normal")

    def _choose_input(self) -> None:
        selected = filedialog.askopenfilename(title="Pilih Video Sumber", filetypes=VIDEO_FILETYPES)
        if not selected:
            return
        src = Path(selected)
        self.input_var.set(str(src))
        self.output_var.set(str(src.with_name(f"{src.stem}_trimmed{src.suffix}")))
        self._probe_input_async(src)

    def _choose_output(self) -> None:
        current_out = Path(self.output_var.get()) if self.output_var.get().strip() else None
        selected = filedialog.asksaveasfilename(
            title="Simpan Video Hasil",
            initialdir=str(current_out.parent) if current_out else None,
            initialfile=current_out.name if current_out else "output_trimmed.mp4",
            defaultextension=".mp4",
            filetypes=VIDEO_FILETYPES,
        )
        if selected:
            self.output_var.set(selected)

    def _probe_input_async(self, src: Path) -> None:
        if not self.ffprobe_path:
            self.info_var.set("FFprobe belum tersedia — info video tidak dapat dibaca otomatis.")
            return
        self.info_var.set("Memeriksa detail video...")

        def worker() -> None:
            try:
                data = probe_file(self.ffprobe_path or "", src)
                self._ui_queue.put(("probe_ok", extract_specs(data)))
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
                "Komponen Video Belum Siap",
                "Pastikan FFmpeg dan FFprobe tersedia, atau pilih lokasinya melalui tombol di kanan bawah.",
            )
            return

        input_str = self.input_var.get().strip()
        output_str = self.output_var.get().strip()
        start_str = self.start_var.get().strip()
        end_str = None if self.to_end_var.get() else self.end_var.get().strip()

        if not input_str or not output_str:
            messagebox.showwarning("Belum Lengkap", "Pilih video sumber dan lokasi penyimpanan terlebih dahulu.")
            return

        self._set_busy(True, "Sedang memotong video tanpa mengurangi kualitas...")
        self._clear_log()
        self._append_log(f"Input : {input_str}")
        self._append_log(f"Output: {output_str}")
        self._append_log(f"Mulai : {start_str} | Sampai: {end_str or 'akhir video'}")

        ffmpeg_bin = self.ffmpeg_path
        ffprobe_bin = self.ffprobe_path

        def worker() -> None:
            try:
                result = trim_video(
                    ffmpeg_path=ffmpeg_bin,
                    ffprobe_path=ffprobe_bin,
                    input_path=input_str,
                    output_path=output_str,
                    start_time=start_str,
                    end_time=end_str,
                    faststart=True,
                )
                self._ui_queue.put(("trim_ok", result))
            except Exception as exc:
                self._ui_queue.put(("trim_err", str(exc)))

        threading.Thread(target=worker, daemon=True).start()

    def _set_busy(self, busy: bool, status: str) -> None:
        self._is_busy = busy
        self.status_var.set(status)
        if busy:
            self.run_btn.configure(state="disabled", bg=ACCENT_DISABLED, cursor="arrow")
            self.progress.start(12)
        else:
            self.run_btn.configure(state="normal", bg=ACCENT, cursor="hand2")
            self.progress.stop()

    def _populate_results(self, orig: dict[str, Any], out: dict[str, Any]) -> None:
        orig_dur = format_duration(orig["duration_sec"]) if orig.get("duration_sec") else "N/A"
        out_dur = format_duration(out["duration_sec"]) if out.get("duration_sec") else "N/A"
        orig_mb = f"{orig['file_size_bytes'] / (1024 * 1024):.2f} MB" if orig.get("file_size_bytes") else "N/A"
        out_mb = f"{out['file_size_bytes'] / (1024 * 1024):.2f} MB" if out.get("file_size_bytes") else "N/A"

        summary_values = {
            "res": (orig.get("video_resolution", "N/A"), out.get("video_resolution", "N/A")),
            "fps": (orig.get("video_frame_rate", "N/A"), out.get("video_frame_rate", "N/A")),
            "dur": (orig_dur, out_dur),
            "size": (orig_mb, out_mb),
            "codec": (orig.get("video_codec", "N/A"), out.get("video_codec", "N/A")),
        }
        for key, (val_orig, val_out) in summary_values.items():
            lbl_orig, lbl_out = self._summary_labels[key]
            lbl_orig.configure(text=val_orig)
            lbl_out.configure(text=val_out)

        self.quality_badge.configure(
            text="Berhasil: resolusi, frame rate, dan kualitas visual tetap 100% identik dengan video asli.",
            fg=STATUS_OK,
        )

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
                        f"{specs['video_resolution']}  ·  {specs['video_frame_rate']}  ·  "
                        f"Durasi {dur}  ·  {size_mb:.2f} MB"
                    )
                elif kind == "probe_err":
                    self.info_var.set(f"Gagal membaca detail video: {payload}")
                elif kind == "trim_ok":
                    result: TrimResult = payload
                    self._set_busy(False, f"Selesai dalam {result.elapsed_sec:.2f} detik.")
                    self._last_output = result.output_path
                    self.open_dir_btn.configure(state="normal", cursor="hand2")
                    self._populate_results(result.orig_specs, result.out_specs)
                    self._append_log("\nPerintah FFmpeg:")
                    self._append_log(" ".join(result.command))
                    self._append_log(f"\nSelesai dalam {result.elapsed_sec:.2f} detik.")
                    self._append_log(
                        "Catatan Keyframe: Karena tanpa re-encode, pemotongan dimulai dari keyframe terdekat "
                        "sebelum waktu mulai yang diminta."
                    )
                elif kind == "trim_err":
                    self._set_busy(False, "Proses gagal. Periksa pesan error di Hasil & Detail.")
                    self._append_log(f"\nERROR:\n{payload}")
                    messagebox.showerror("Gagal Memotong Video", str(payload))
        except queue.Empty:
            pass
        finally:
            self.after(100, self._poll_queue)

    def _open_help_dialog(self) -> None:
        if self._help_window is not None and self._help_window.winfo_exists():
            self._help_window.lift()
            self._help_window.focus_force()
            return

        win = tk.Toplevel(self)
        self._help_window = win
        win.title("AlapHD — Bantuan & Panduan")
        win.configure(bg=BG_MAIN)
        win.transient(self)
        win.resizable(False, False)

        w = int(580 * self._dpi_scale)
        h = int(560 * self._dpi_scale)
        x = self.winfo_x() + max(0, (self.winfo_width() - w) // 2)
        y = self.winfo_y() + max(0, (self.winfo_height() - h) // 2)
        win.geometry(f"{w}x{h}+{x}+{y}")

        wrap = tk.Frame(win, bg=BG_MAIN, padx=20, pady=18)
        wrap.pack(fill="both", expand=True)
        wrap.columnconfigure(0, weight=1)
        wrap.rowconfigure(1, weight=1)

        tk.Label(wrap, text="Panduan Penggunaan & Istilah", bg=BG_MAIN, fg=FG_PRIMARY, font=("Segoe UI", 13, "bold")).grid(
            row=0, column=0, sticky="w", pady=(0, 10)
        )

        card = self._make_card(wrap)
        card.grid(row=1, column=0, sticky="nsew")
        card.columnconfigure(0, weight=1)
        card.rowconfigure(0, weight=1)

        txt = tk.Text(
            card,
            bg=BG_CARD,
            fg=FG_SECONDARY,
            relief="flat",
            bd=0,
            wrap="word",
            font=("Segoe UI", 9),
            highlightthickness=0,
            padx=6,
            pady=4,
        )
        scroll = ttk.Scrollbar(card, orient="vertical", command=txt.yview)
        txt.configure(yscrollcommand=scroll.set)
        txt.grid(row=0, column=0, sticky="nsew")
        scroll.grid(row=0, column=1, sticky="ns")

        txt.tag_configure("heading", foreground=FG_PRIMARY, font=("Segoe UI", 10, "bold"), spacing1=10, spacing3=6)
        txt.tag_configure(
            "step",
            foreground=FG_SECONDARY,
            font=("Segoe UI", 9),
            lmargin1=2,
            lmargin2=18,
            spacing1=2,
            spacing2=4,
            spacing3=6,
        )
        txt.tag_configure("term", foreground=STATUS_OK, font=("Segoe UI", 9, "bold"), spacing1=8, spacing2=2, spacing3=2)
        txt.tag_configure("body", foreground=FG_SECONDARY, font=("Segoe UI", 9), spacing1=0, spacing2=4, spacing3=6)

        sections = [
            ("heading", "Cara Pakai Singkat\n"),
            ("step", "1. Pilih Video Sumber dan tentukan lokasi Simpan Hasil.\n"),
            (
                "step",
                "2. Atur waktu Mulai dari / Sampai jika ingin memotong bagian tertentu. Biarkan 00:00:00 dan 'Sampai akhir video' aktif jika ingin memproses utuh.\n",
            ),
            (
                "step",
                "3. Klik 'Potong Video'. Setelah selesai, buka folder hasil atau cek halaman 'Hasil & Detail' di kanan atas.\n",
            ),
            ("heading", "Penjelasan Istilah\n"),
            ("term", "FFmpeg\n"),
            (
                "body",
                "Mesin utama pemroses video yang menyalin dan memotong aliran gambar serta suara tanpa menurunkan kualitas.\n",
            ),
            ("term", "FFprobe\n"),
            (
                "body",
                "Alat pendamping FFmpeg untuk membaca detail teknis video seperti resolusi, FPS, durasi, bitrate, dan codec.\n",
            ),
            ("term", "Stream Copy (Tanpa Re-encode)\n"),
            (
                "body",
                "Video dan audio disalin langsung apa adanya tanpa dikompres ulang. Hasilnya 100% identik dengan video asli dan prosesnya sangat cepat.\n",
            ),
            ("term", "Faststart (Aktif Otomatis)\n"),
            (
                "body",
                "Menata metadata MP4 di awal file agar video langsung terputar saat diunggah ke TikTok, media sosial, atau browser.\n",
            ),
            ("term", "Catatan Titik Potong (Keyframe)\n"),
            (
                "body",
                "Karena tanpa re-encode, pemotongan dimulai dari titik keyframe terdekat sebelum waktu mulai yang kamu masukkan, sehingga bisa bergeser tipis sepersekian detik.\n",
            ),
        ]
        for tag, content in sections:
            txt.insert("end", content, tag)
        txt.configure(state="disabled")

        btn_row = tk.Frame(wrap, bg=BG_MAIN)
        btn_row.grid(row=2, column=0, sticky="e", pady=(12, 0))
        self._make_button(btn_row, "Tutup", win.destroy, primary=True).pack(side="right")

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
