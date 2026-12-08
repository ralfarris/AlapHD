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
BG_INPUT_DISABLED = "#1e232a"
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


def _render_rounded_rect(
    width: int,
    height: int,
    radius: int,
    fill: str,
    bg: str,
    outline: str | None = None,
    outline_width: int = 1,
) -> Any:
    """Render an anti-aliased rounded rectangle PhotoImage via Pillow."""
    if Image is None or ImageDraw is None or ImageTk is None or width < 2 or height < 2:
        return None
    scale = 4
    w, h = width * scale, height * scale
    r = min(radius * scale, w // 2, h // 2)
    img = Image.new("RGBA", (w, h), bg)
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle(
        [0, 0, w - 1, h - 1],
        radius=r,
        fill=fill,
        outline=outline,
        width=outline_width * scale if outline else 0,
    )
    return ImageTk.PhotoImage(img.resize((width, height), Image.Resampling.LANCZOS))


class RoundedCard(tk.Canvas):
    """Canvas-backed container with subtle anti-aliased rounded corners."""

    def __init__(
        self,
        parent: tk.Widget,
        bg_outer: str = BG_MAIN,
        bg_inner: str = BG_CARD,
        border_color: str | None = BORDER_SOFT,
        radius: int = 14,
        padx: int = 16,
        pady: int = 14,
        auto_height: bool = True,
        auto_width: bool = False,
    ) -> None:
        super().__init__(parent, bg=bg_outer, highlightthickness=0, bd=0)
        self._bg_outer = bg_outer
        self._bg_inner = bg_inner
        self._border_color = border_color
        self._radius = radius
        self._padx = padx
        self._pady = pady
        self._auto_height = auto_height
        self._auto_width = auto_width
        self._bg_img: Any = None
        self._last_size = (0, 0)

        self.body = tk.Frame(self, bg=bg_inner)
        self._win_id = self.create_window(padx, pady, window=self.body, anchor="nw")

        self.bind("<Configure>", self._on_canvas_configure)
        if auto_height or auto_width:
            self.body.bind("<Configure>", self._on_body_configure)

    def _on_body_configure(self, _event: Any = None) -> None:
        if self._auto_height:
            req_h = self.body.winfo_reqheight() + self._pady * 2
            if int(self.cget("height")) != req_h:
                self.configure(height=req_h)
        if self._auto_width:
            req_w = self.body.winfo_reqwidth() + self._padx * 2
            if int(self.cget("width")) != req_w:
                self.configure(width=req_w)

    def _on_canvas_configure(self, event: Any) -> None:
        w, h = event.width, event.height
        if w < 4 or h < 4:
            return
        inner_w = max(1, w - self._padx * 2)
        inner_h = max(1, h - self._pady * 2)
        self.itemconfigure(self._win_id, width=inner_w)
        if not self._auto_height:
            self.itemconfigure(self._win_id, height=inner_h)

        if (w, h) == self._last_size:
            return
        self._last_size = (w, h)
        self._redraw_bg(w, h)

    def _redraw_bg(self, w: int, h: int) -> None:
        self.delete("bg_shape")
        img = _render_rounded_rect(w, h, self._radius, self._bg_inner, self._bg_outer, self._border_color, 1)
        if img is not None:
            self._bg_img = img
            self.create_image(0, 0, anchor="nw", image=img, tags="bg_shape")
            self.tag_lower("bg_shape")
        else:
            self.create_rectangle(
                0, 0, w - 1, h - 1, fill=self._bg_inner, outline=self._border_color or self._bg_inner, tags="bg_shape"
            )
            self.tag_lower("bg_shape")


class RoundedEntry(RoundedCard):
    """Single-line text input inside a subtle rounded container."""

    def __init__(
        self,
        parent: tk.Widget,
        textvariable: tk.StringVar,
        width: int | None = None,
        state: str = "normal",
        bg_outer: str = BG_CARD,
    ) -> None:
        super().__init__(
            parent,
            bg_outer=bg_outer,
            bg_inner=BG_INPUT,
            border_color=BORDER_SOFT,
            radius=9,
            padx=10,
            pady=6,
            auto_height=True,
        )
        entry_kwargs: dict[str, Any] = {
            "textvariable": textvariable,
            "bg": BG_INPUT,
            "fg": FG_PRIMARY,
            "insertbackground": FG_PRIMARY,
            "disabledbackground": BG_INPUT,
            "disabledforeground": FG_MUTED,
            "highlightthickness": 0,
            "relief": "flat",
            "bd": 0,
            "font": ("Segoe UI", 10),
            "state": state,
        }
        if width is not None:
            entry_kwargs["width"] = width
            self.configure(width=width * 9 + 20)
        self.entry = tk.Entry(self.body, **entry_kwargs)
        self.entry.pack(fill="x", expand=True)

    def set_state(self, state: str) -> None:
        self.entry.configure(state=state)
        self._border_color = "#262c35" if state == "disabled" else BORDER_SOFT
        w, h = self.winfo_width(), self.winfo_height()
        if w > 4 and h > 4:
            self._redraw_bg(w, h)


class RoundedButton(tk.Canvas):
    """Anti-aliased rounded button with hover and disabled states."""

    def __init__(
        self,
        parent: tk.Widget,
        text: str,
        command: Any,
        bg_outer: str = BG_MAIN,
        primary: bool = False,
        state: str = "normal",
        padx: int | None = None,
        pady: int | None = None,
        font: tuple[str, int, str] | tuple[str, int] | None = None,
        radius: int = 8,
    ) -> None:
        self._command = command
        self._text = text
        self._bg_outer = bg_outer
        self._primary = primary
        self._state = state
        self._hovered = False
        self._radius = radius
        self._bg_img: Any = None

        self._bg_normal = ACCENT if primary else BTN_SOFT
        self._bg_hover = ACCENT_HOVER if primary else BTN_SOFT_HOVER
        self._bg_disabled = ACCENT_DISABLED if primary else "#242a32"
        self._fg_normal = "#eef4f4" if primary else FG_PRIMARY
        self._fg_disabled = FG_MUTED

        self._font = font or (("Segoe UI", 10, "bold") if primary else ("Segoe UI", 9))
        self._padx = padx if padx is not None else (20 if primary else 14)
        self._pady = pady if pady is not None else (9 if primary else 6)

        probe = tk.Label(parent, text=text, font=self._font)
        req_w = probe.winfo_reqwidth() + self._padx * 2
        req_h = probe.winfo_reqheight() + self._pady * 2
        probe.destroy()

        super().__init__(
            parent,
            width=req_w,
            height=req_h,
            bg=bg_outer,
            highlightthickness=0,
            bd=0,
            cursor="hand2" if state == "normal" else "arrow",
        )
        self.bind("<Configure>", lambda _e: self._redraw())
        self.bind("<Enter>", lambda _e: self._on_hover(True))
        self.bind("<Leave>", lambda _e: self._on_hover(False))
        self.bind("<Button-1>", self._on_click)
        self._redraw()

    def set_colors(self, bg_normal: str, bg_hover: str, fg_normal: str) -> None:
        self._bg_normal = bg_normal
        self._bg_hover = bg_hover
        self._fg_normal = fg_normal
        self._redraw()

    def set_state(self, state: str) -> None:
        self._state = state
        self.configure(cursor="hand2" if state == "normal" else "arrow")
        if state != "normal":
            self._hovered = False
        self._redraw()

    def invoke(self) -> None:
        if self._state == "normal" and self._command:
            self._command()

    def _on_hover(self, hovered: bool) -> None:
        if self._state != "normal":
            return
        self._hovered = hovered
        self._redraw()

    def _on_click(self, _event: Any = None) -> None:
        self.invoke()

    def _redraw(self) -> None:
        w = max(self.winfo_width(), int(self.cget("width")))
        h = max(self.winfo_height(), int(self.cget("height")))
        if w < 4 or h < 4:
            return
        self.delete("all")
        if self._state != "normal":
            fill = self._bg_disabled
            fg = self._fg_disabled
        elif self._hovered:
            fill = self._bg_hover
            fg = self._fg_normal
        else:
            fill = self._bg_normal
            fg = self._fg_normal

        img = _render_rounded_rect(w, h, self._radius, fill, self._bg_outer)
        if img is not None:
            self._bg_img = img
            self.create_image(0, 0, anchor="nw", image=img)
        else:
            self.create_rectangle(0, 0, w, h, fill=fill, outline=fill)
        self.create_text(w // 2, h // 2, text=self._text, fill=fg, font=self._font)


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


class SlimScrollbar(tk.Canvas):
    """Minimalist pill-shaped vertical scrollbar inspired by modern editors."""

    def __init__(
        self,
        parent: tk.Widget,
        command: Any,
        bg_track: str = BG_CARD,
        thumb_color: str = "#3e4754",
        thumb_hover: str = "#586575",
        width: int = 10,
    ) -> None:
        super().__init__(parent, width=width, bg=bg_track, highlightthickness=0, bd=0)
        self._command = command
        self._bg_track = bg_track
        self._thumb_color = thumb_color
        self._thumb_hover = thumb_hover
        self._lo = 0.0
        self._hi = 1.0
        self._hovered = False
        self._dragging = False
        self._drag_start_y = 0
        self._drag_start_lo = 0.0
        self._thumb_img: Any = None

        self.bind("<Configure>", lambda _e: self._redraw())
        self.bind("<Enter>", lambda _e: self._set_hover(True))
        self.bind("<Leave>", lambda _e: self._set_hover(False))
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_drag)
        self.bind("<ButtonRelease-1>", self._on_release)

    def set(self, first: str | float, last: str | float) -> None:
        self._lo = max(0.0, min(1.0, float(first)))
        self._hi = max(0.0, min(1.0, float(last)))
        self._redraw()

    def _set_hover(self, hovered: bool) -> None:
        self._hovered = hovered
        self._redraw()

    def _thumb_bounds(self, h: int) -> tuple[int, int]:
        usable = max(1, h - 8)
        y1 = 4 + int(self._lo * usable)
        y2 = 4 + int(self._hi * usable)
        if y2 - y1 < 24:
            y2 = min(h - 4, y1 + 24)
            y1 = max(4, y2 - 24)
        return y1, y2

    def _on_press(self, event: Any) -> None:
        if self._lo <= 0.0 and self._hi >= 1.0:
            return
        h = max(1, self.winfo_height())
        y1, y2 = self._thumb_bounds(h)
        if y1 <= event.y <= y2:
            self._dragging = True
            self._drag_start_y = event.y
            self._drag_start_lo = self._lo
            self._redraw()
        else:
            span = self._hi - self._lo
            target = max(0.0, min(1.0 - span, (event.y / h) - span / 2))
            self._command("moveto", target)

    def _on_drag(self, event: Any) -> None:
        if not self._dragging:
            return
        usable = max(1, self.winfo_height() - 8)
        span = self._hi - self._lo
        delta = (event.y - self._drag_start_y) / usable
        target = max(0.0, min(1.0 - span, self._drag_start_lo + delta))
        self._command("moveto", target)

    def _on_release(self, _event: Any = None) -> None:
        if self._dragging:
            self._dragging = False
            self._redraw()

    def _redraw(self) -> None:
        self.delete("all")
        w = max(self.winfo_width(), int(self.cget("width")))
        h = self.winfo_height()
        if h < 12 or (self._lo <= 0.0 and self._hi >= 1.0):
            return

        y1, y2 = self._thumb_bounds(h)
        pill_w = max(4, w - 4)
        pill_h = max(8, y2 - y1)
        x = (w - pill_w) // 2
        color = self._thumb_hover if (self._hovered or self._dragging) else self._thumb_color
        img = _render_rounded_rect(pill_w, pill_h, pill_w // 2, color, self._bg_track)
        if img is not None:
            self._thumb_img = img
            self.create_image(x, y1, anchor="nw", image=img)
        else:
            self.create_rectangle(x, y1, x + pill_w, y2, fill=color, outline=color)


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

        if self._img_normal is not None:
            self._canvas.create_image(0, 0, anchor="nw", image=self._img_normal)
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
        win_h = min(int(530 * dpi_scale), int(self.winfo_screenheight() * 0.90))
        min_w = min(int(720 * dpi_scale), win_w)
        min_h = min(int(480 * dpi_scale), win_h)

        self.geometry(f"{win_w}x{win_h}")
        self.minsize(min_w, min_h)
        self.configure(bg=BG_MAIN)
        self._dpi_scale = dpi_scale

        self._ui_queue: queue.Queue[tuple[str, Any]] = queue.Queue()
        self._is_busy = False
        self._last_output: Path | None = None
        self._help_window: tk.Toplevel | None = None
        self._pages: dict[str, tk.Frame] = {}
        self._nav_buttons: dict[str, RoundedButton] = {}
        self._active_page = "trim"
        self._result_tabs: dict[str, RoundedCard] = {}
        self._result_tab_buttons: dict[str, RoundedButton] = {}
        self._active_result_tab = "summary"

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
        self.show_result_tab("summary")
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
            bordercolor=BG_CARD,
            lightcolor=BG_CARD,
            darkcolor=BG_CARD,
            borderwidth=0,
            rowheight=28,
            font=("Segoe UI", 9),
        )
        style.configure(
            "Soft.Treeview.Heading",
            background=BG_SUBTLE,
            foreground=FG_PRIMARY,
            bordercolor=BG_SUBTLE,
            lightcolor=BG_SUBTLE,
            darkcolor=BG_SUBTLE,
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            padding=(8, 6),
        )
        style.map(
            "Soft.Treeview.Heading",
            background=[("active", "#303945"), ("pressed", "#303945")],
            foreground=[("active", FG_PRIMARY), ("pressed", FG_PRIMARY)],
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

    def _build_ui(self) -> None:
        container = tk.Frame(self, bg=BG_MAIN, padx=24, pady=18)
        container.pack(fill="both", expand=True)
        container.columnconfigure(0, weight=1)
        container.rowconfigure(1, weight=1)

        # Top Bar: Brand + Rounded Segmented Page Switcher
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

        nav_pill = RoundedCard(
            top_bar,
            bg_outer=BG_MAIN,
            bg_inner=BG_SUBTLE,
            border_color=BORDER_SOFT,
            radius=11,
            padx=4,
            pady=4,
            auto_width=True,
        )
        nav_pill.grid(row=0, column=1, sticky="e")

        for page_id, label in (("trim", "Potong Video"), ("results", "Hasil & Detail")):
            btn = RoundedButton(
                nav_pill.body,
                text=label,
                command=lambda pid=page_id: self.show_page(pid),
                bg_outer=BG_SUBTLE,
                padx=14,
                pady=6,
                font=("Segoe UI", 9, "bold"),
                radius=7,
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

        RoundedButton(footer, "Lokasi FFmpeg", lambda: self._pick_tool("ffmpeg"), bg_outer=BG_MAIN, radius=7).grid(
            row=0, column=1, padx=(6, 0)
        )
        RoundedButton(footer, "Lokasi FFprobe", lambda: self._pick_tool("ffprobe"), bg_outer=BG_MAIN, radius=7).grid(
            row=0, column=2, padx=(6, 0)
        )

    def _build_trim_page(self, parent: tk.Widget) -> tk.Frame:
        page = tk.Frame(parent, bg=BG_MAIN)
        page.columnconfigure(0, weight=1)

        # Card 1 — Pilih Video
        file_card = RoundedCard(page, bg_outer=BG_MAIN, bg_inner=BG_CARD, border_color=BORDER_SOFT, radius=14, padx=18, pady=14)
        file_card.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        fc = file_card.body
        fc.columnconfigure(1, weight=1)

        tk.Label(fc, text="1. Pilih Video", bg=BG_CARD, fg=FG_PRIMARY, font=("Segoe UI", 10, "bold")).grid(
            row=0, column=0, columnspan=3, sticky="w", pady=(0, 10)
        )

        tk.Label(fc, text="Video Sumber", bg=BG_CARD, fg=FG_SECONDARY, font=("Segoe UI", 9)).grid(
            row=1, column=0, sticky="w", padx=(0, 12), pady=4
        )
        RoundedEntry(fc, textvariable=self.input_var, bg_outer=BG_CARD).grid(row=1, column=1, sticky="ew", pady=4)
        self._pick_input_btn = RoundedButton(fc, "Pilih File...", self._choose_input, bg_outer=BG_CARD, radius=7)
        self._pick_input_btn.grid(row=1, column=2, sticky="ew", padx=(10, 0), pady=4)

        tk.Label(fc, text="Simpan Hasil", bg=BG_CARD, fg=FG_SECONDARY, font=("Segoe UI", 9)).grid(
            row=2, column=0, sticky="w", padx=(0, 12), pady=4
        )
        RoundedEntry(fc, textvariable=self.output_var, bg_outer=BG_CARD).grid(row=2, column=1, sticky="ew", pady=4)
        self._pick_output_btn = RoundedButton(fc, "Ubah Lokasi...", self._choose_output, bg_outer=BG_CARD, radius=7)
        self._pick_output_btn.grid(row=2, column=2, sticky="ew", padx=(10, 0), pady=4)

        info_pill = RoundedCard(fc, bg_outer=BG_CARD, bg_inner=BG_SUBTLE, border_color=None, radius=8, padx=12, pady=7)
        info_pill.grid(row=3, column=0, columnspan=3, sticky="ew", pady=(10, 0))
        tk.Label(info_pill.body, textvariable=self.info_var, bg=BG_SUBTLE, fg=FG_SECONDARY, font=("Segoe UI", 9)).pack(
            anchor="w"
        )

        # Card 2 — Potong video (bila diperlukan)
        trim_card = RoundedCard(page, bg_outer=BG_MAIN, bg_inner=BG_CARD, border_color=BORDER_SOFT, radius=14, padx=18, pady=14)
        trim_card.grid(row=1, column=0, sticky="ew", pady=(0, 14))
        tc = trim_card.body
        tc.columnconfigure(3, weight=1)

        tk.Label(tc, text="2. Potong video (bila diperlukan)", bg=BG_CARD, fg=FG_PRIMARY, font=("Segoe UI", 10, "bold")).grid(
            row=0, column=0, columnspan=4, sticky="w", pady=(0, 10)
        )

        tk.Label(tc, text="Mulai dari", bg=BG_CARD, fg=FG_SECONDARY, font=("Segoe UI", 9)).grid(
            row=1, column=0, sticky="w", padx=(0, 10)
        )
        RoundedEntry(tc, textvariable=self.start_var, width=14, bg_outer=BG_CARD).grid(row=1, column=1, sticky="w")

        tk.Label(tc, text="Sampai", bg=BG_CARD, fg=FG_SECONDARY, font=("Segoe UI", 9)).grid(
            row=1, column=2, sticky="w", padx=(22, 10)
        )
        end_box = tk.Frame(tc, bg=BG_CARD)
        end_box.grid(row=1, column=3, sticky="w")
        self.end_entry = RoundedEntry(end_box, textvariable=self.end_var, width=14, state="disabled", bg_outer=BG_CARD)
        self.end_entry.pack(side="left")
        CircleToggle(
            end_box,
            text="Sampai akhir video",
            variable=self.to_end_var,
            command=self._toggle_end_entry,
            dpi_scale=self._dpi_scale,
        ).pack(side="left", padx=(12, 0))

        tk.Label(
            tc,
            text="Format waktu: detik (contoh: 90 atau 1.57) atau HH:MM:SS (contoh: 00:01:57)",
            bg=BG_CARD,
            fg=FG_MUTED,
            font=("Segoe UI", 8),
        ).grid(row=2, column=0, columnspan=4, sticky="w", pady=(8, 0))

        # Action Row
        action_row = tk.Frame(page, bg=BG_MAIN)
        action_row.grid(row=2, column=0, sticky="ew")
        action_row.columnconfigure(2, weight=1)

        self.run_btn = RoundedButton(action_row, "Potong Video", self._start_trim, bg_outer=BG_MAIN, primary=True, radius=8)
        self.run_btn.grid(row=0, column=0, sticky="w")

        self.open_dir_btn = RoundedButton(
            action_row,
            "Buka Folder Hasil",
            self._open_output_folder,
            bg_outer=BG_MAIN,
            primary=False,
            state="disabled",
            radius=8,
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
        page.rowconfigure(1, weight=1)

        # Rounded sub-tab bar (replaces rectangular ttk.Notebook)
        tab_bar_wrap = tk.Frame(page, bg=BG_MAIN)
        tab_bar_wrap.grid(row=0, column=0, sticky="w", pady=(0, 10))

        tab_pill = RoundedCard(
            tab_bar_wrap,
            bg_outer=BG_MAIN,
            bg_inner=BG_SUBTLE,
            border_color=BORDER_SOFT,
            radius=10,
            padx=4,
            pady=4,
            auto_width=True,
        )
        tab_pill.pack(side="left")

        for tab_id, label in (
            ("summary", "Ringkasan Hasil"),
            ("detail", "Detail Teknis"),
            ("log", "Log Proses"),
        ):
            btn = RoundedButton(
                tab_pill.body,
                text=label,
                command=lambda tid=tab_id: self.show_result_tab(tid),
                bg_outer=BG_SUBTLE,
                padx=14,
                pady=5,
                font=("Segoe UI", 9),
                radius=7,
            )
            btn.pack(side="left", padx=2)
            self._result_tab_buttons[tab_id] = btn

        tab_host = tk.Frame(page, bg=BG_MAIN)
        tab_host.grid(row=1, column=0, sticky="nsew")
        tab_host.columnconfigure(0, weight=1)
        tab_host.rowconfigure(0, weight=1)

        # Tab 1: Ringkasan Hasil
        summary_card = RoundedCard(
            tab_host, bg_outer=BG_MAIN, bg_inner=BG_CARD, border_color=BORDER_SOFT, radius=14, padx=20, pady=16, auto_height=False
        )
        st = summary_card.body
        st.columnconfigure(1, weight=1)
        st.columnconfigure(2, weight=1)

        tk.Label(st, text="", bg=BG_CARD).grid(row=0, column=0, sticky="w", pady=(0, 10))
        tk.Label(st, text="Video Asli", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 9, "bold")).grid(
            row=0, column=1, sticky="w", pady=(0, 10)
        )
        tk.Label(st, text="Hasil Potongan", bg=BG_CARD, fg=STATUS_OK, font=("Segoe UI", 9, "bold")).grid(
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
            tk.Label(st, text=title, bg=BG_CARD, fg=FG_SECONDARY, font=("Segoe UI", 9)).grid(
                row=idx, column=0, sticky="w", padx=(0, 28), pady=7
            )
            lbl_orig = tk.Label(st, text="—", bg=BG_CARD, fg=FG_PRIMARY, font=("Segoe UI", 9))
            lbl_orig.grid(row=idx, column=1, sticky="w", pady=7)
            lbl_out = tk.Label(st, text="—", bg=BG_CARD, fg=FG_PRIMARY, font=("Segoe UI", 9))
            lbl_out.grid(row=idx, column=2, sticky="w", pady=7)
            self._summary_labels[key] = (lbl_orig, lbl_out)

        badge_card = RoundedCard(st, bg_outer=BG_CARD, bg_inner=BG_SUBTLE, border_color=None, radius=9, padx=12, pady=9)
        badge_card.grid(row=len(summary_rows) + 1, column=0, columnspan=3, sticky="ew", pady=(14, 0))
        self.quality_badge = tk.Label(
            badge_card.body,
            text="Belum ada proses pemotongan yang dijalankan.",
            bg=BG_SUBTLE,
            fg=FG_SECONDARY,
            font=("Segoe UI", 9),
            anchor="w",
        )
        self.quality_badge.pack(fill="x", anchor="w")

        # Tab 2: Detail Teknis
        detail_card = RoundedCard(
            tab_host, bg_outer=BG_MAIN, bg_inner=BG_CARD, border_color=BORDER_SOFT, radius=14, padx=14, pady=14, auto_height=False
        )
        dt = detail_card.body
        dt.columnconfigure(0, weight=1)
        dt.rowconfigure(0, weight=1)

        self.tree = ttk.Treeview(dt, columns=("spec", "orig", "out"), show="headings", style="Soft.Treeview")
        self.tree.heading("spec", text="Spesifikasi", anchor="w")
        self.tree.heading("orig", text="Video Asli", anchor="w")
        self.tree.heading("out", text="Hasil Potongan", anchor="w")
        self.tree.column("spec", width=170, anchor="w")
        self.tree.column("orig", width=290, anchor="w")
        self.tree.column("out", width=290, anchor="w")

        tree_scroll = SlimScrollbar(dt, command=self.tree.yview, bg_track=BG_CARD)
        self.tree.configure(yscrollcommand=tree_scroll.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        tree_scroll.grid(row=0, column=1, sticky="ns", padx=(4, 0))

        # Tab 3: Log Proses
        log_card = RoundedCard(
            tab_host, bg_outer=BG_MAIN, bg_inner=BG_CARD, border_color=BORDER_SOFT, radius=14, padx=14, pady=14, auto_height=False
        )
        lt = log_card.body
        lt.columnconfigure(0, weight=1)
        lt.rowconfigure(0, weight=1)

        self.log_text = tk.Text(
            lt,
            bg=BG_CARD,
            fg=FG_SECONDARY,
            insertbackground=FG_PRIMARY,
            relief="flat",
            bd=0,
            highlightthickness=0,
            font=("Consolas", 9),
            wrap="word",
            padx=6,
            pady=6,
            state="disabled",
        )
        log_scroll = SlimScrollbar(lt, command=self.log_text.yview, bg_track=BG_CARD)
        self.log_text.configure(yscrollcommand=log_scroll.set)
        self.log_text.grid(row=0, column=0, sticky="nsew")
        log_scroll.grid(row=0, column=1, sticky="ns", padx=(4, 0))

        self._result_tabs = {
            "summary": summary_card,
            "detail": detail_card,
            "log": log_card,
        }
        for card in self._result_tabs.values():
            card.grid(row=0, column=0, sticky="nsew")

        return page

    def show_result_tab(self, tab_id: str) -> None:
        if tab_id not in self._result_tabs:
            return
        self._active_result_tab = tab_id
        tk.Misc.tkraise(self._result_tabs[tab_id])
        for tid, btn in self._result_tab_buttons.items():
            is_active = tid == tab_id
            btn.set_colors(
                bg_normal=BTN_SOFT_HOVER if is_active else BG_SUBTLE,
                bg_hover=BTN_SOFT_HOVER,
                fg_normal=FG_PRIMARY if is_active else FG_MUTED,
            )

    def show_page(self, page_id: str) -> None:
        if page_id not in self._pages:
            return
        self._active_page = page_id
        self._pages[page_id].tkraise()
        for pid, btn in self._nav_buttons.items():
            is_active = pid == page_id
            btn.set_colors(
                bg_normal=ACCENT if is_active else BG_SUBTLE,
                bg_hover=ACCENT_HOVER if is_active else BTN_SOFT_HOVER,
                fg_normal="#eef4f4" if is_active else FG_MUTED,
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
        self.end_entry.set_state("disabled" if self.to_end_var.get() else "normal")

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
            self.run_btn.set_state("disabled")
            self.progress.start(12)
        else:
            self.run_btn.set_state("normal")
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
                    self.open_dir_btn.set_state("normal")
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

        card = RoundedCard(
            wrap, bg_outer=BG_MAIN, bg_inner=BG_CARD, border_color=BORDER_SOFT, radius=10, padx=14, pady=12, auto_height=False
        )
        card.grid(row=1, column=0, sticky="nsew")
        cb = card.body
        cb.columnconfigure(0, weight=1)
        cb.rowconfigure(0, weight=1)

        txt = tk.Text(
            cb,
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
        scroll = SlimScrollbar(cb, command=txt.yview, bg_track=BG_CARD)
        txt.configure(yscrollcommand=scroll.set)
        txt.grid(row=0, column=0, sticky="nsew")
        scroll.grid(row=0, column=1, sticky="ns", padx=(4, 0))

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
        RoundedButton(btn_row, "Tutup", win.destroy, bg_outer=BG_MAIN, primary=True, radius=8).pack(side="right")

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
