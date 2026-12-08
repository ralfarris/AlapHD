"""Core lossless video trimming and probing engine for AlapHD."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any


class VideoEngineError(Exception):
    """Domain error for invalid inputs, missing tools, or FFmpeg failures."""


FFMPEG_FALLBACKS = [
    r"C:\Users\meuti\MediaGet2\ffmpeg.exe",
    r"C:\Program Files\Streamlabs OBS\resources\app.asar.unpacked\node_modules\obs-studio-node\ffmpeg.exe",
]

FFPROBE_FALLBACKS = [
    r"C:\Program Files\Streamlabs OBS\resources\app.asar.unpacked\node_modules\obs-studio-node\ffprobe.exe",
    r"C:\Users\meuti\MediaGet2\ffprobe.exe",
]

SPEC_LABELS = [
    ("container_format", "Format Kontainer"),
    ("container_duration", "Durasi Kontainer"),
    ("file_size_display", "Ukuran File"),
    ("overall_bitrate", "Bitrate Total"),
    ("video_codec", "Codec Video"),
    ("video_profile", "Profil Video"),
    ("video_resolution", "Resolusi"),
    ("video_aspect_ratio", "Aspect Ratio"),
    ("video_frame_rate", "Frame Rate"),
    ("video_pix_fmt", "Pixel Format"),
    ("video_colors", "Color Space"),
    ("video_bitrate", "Bitrate Video"),
    ("video_duration", "Durasi Video"),
    ("video_frame_count", "Jumlah Frame"),
    ("audio_codec", "Codec Audio"),
    ("audio_profile", "Profil Audio"),
    ("audio_sample_rate", "Sample Rate"),
    ("audio_channels", "Channel Audio"),
    ("audio_bitrate", "Bitrate Audio"),
    ("audio_duration", "Durasi Audio"),
]


@dataclass(frozen=True)
class TrimResult:
    """Result payload returned after a lossless trim operation."""

    output_path: Path
    orig_specs: dict[str, Any]
    out_specs: dict[str, Any]
    command: list[str]
    elapsed_sec: float


def _subprocess_kwargs() -> dict[str, Any]:
    """Hide console windows on Windows when invoked from a GUI process."""
    if sys.platform == "win32":
        return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)}
    return {}


def find_tool(name: str, fallback_paths: list[str] | None = None) -> str:
    """Locate executable from bundled dir, PATH, imageio-ffmpeg, or fallbacks."""
    exe_name = f"{name}.exe" if sys.platform == "win32" and not name.endswith(".exe") else name

    # 1. Bundled location (PyInstaller _MEIPASS or local bin/ folder)
    candidate_dirs: list[Path] = []
    if hasattr(sys, "_MEIPASS"):
        meipass = Path(getattr(sys, "_MEIPASS"))
        candidate_dirs.extend([meipass, meipass / "bin"])
    app_dir = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
    candidate_dirs.extend([app_dir, app_dir / "bin"])

    for directory in candidate_dirs:
        candidate = directory / exe_name
        if candidate.is_file():
            return str(candidate)

    # 2. System PATH
    system_path = shutil.which(name)
    if system_path and os.path.isfile(system_path):
        return system_path

    # 3. Optional imageio-ffmpeg fallback for ffmpeg
    if name.lower().startswith("ffmpeg"):
        try:
            import imageio_ffmpeg  # type: ignore

            bundled_ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
            if bundled_ffmpeg and os.path.isfile(bundled_ffmpeg):
                return bundled_ffmpeg
        except Exception:
            pass

    # 4. Known local fallback paths
    for p in fallback_paths or []:
        if os.path.isfile(p):
            return p

    raise VideoEngineError(f"Executable '{name}' tidak ditemukan di PATH maupun lokasi fallback.")


def parse_timestamp(value: str) -> float:
    """Parse seconds ('1.57', '90') or 'MM:SS' / 'HH:MM:SS(.ms)' into float seconds."""
    text = value.strip()
    if not text:
        raise VideoEngineError("Timestamp tidak boleh kosong.")

    if ":" not in text:
        try:
            sec = float(text)
        except ValueError as exc:
            raise VideoEngineError(f"Format timestamp tidak valid: '{value}'") from exc
        if sec < 0:
            raise VideoEngineError("Timestamp tidak boleh bernilai negatif.")
        return sec

    parts = text.split(":")
    if len(parts) not in (2, 3):
        raise VideoEngineError(f"Format timestamp tidak valid: '{value}'")

    try:
        nums = [float(p) for p in parts]
    except ValueError as exc:
        raise VideoEngineError(f"Format timestamp tidak valid: '{value}'") from exc

    if any(n < 0 for n in nums):
        raise VideoEngineError("Timestamp tidak boleh bernilai negatif.")

    if len(nums) == 2:
        minutes, seconds = nums
        if seconds >= 60:
            raise VideoEngineError(f"Detik harus < 60 pada format MM:SS: '{value}'")
        return minutes * 60 + seconds

    hours, minutes, seconds = nums
    if minutes >= 60 or seconds >= 60:
        raise VideoEngineError(f"Menit dan detik harus < 60 pada format HH:MM:SS: '{value}'")
    return hours * 3600 + minutes * 60 + seconds


def format_duration(seconds: float) -> str:
    """Format seconds into HH:MM:SS.cc string."""
    if seconds < 0:
        seconds = 0.0
    hours = int(seconds // 3600)
    rem = seconds % 3600
    minutes = int(rem // 60)
    secs = rem % 60
    return f"{hours:02d}:{minutes:02d}:{secs:05.2f}"


def _format_fps(rate_str: str | None) -> str:
    if not rate_str or rate_str == "0/0":
        return "N/A"
    if "/" in rate_str:
        num_s, den_s = rate_str.split("/", 1)
        try:
            num, den = float(num_s), float(den_s)
            if den > 0:
                val = num / den
                return f"{val:.2f}".rstrip("0").rstrip(".") + " fps"
        except ValueError:
            pass
    return f"{rate_str} fps"


def probe_file(ffprobe_path: str, filepath: str | Path) -> dict[str, Any]:
    """Run ffprobe on the media file and return parsed JSON metadata."""
    target = Path(filepath)
    if not target.is_file():
        raise VideoEngineError(f"File input tidak ditemukan: {target}")

    cmd = [
        ffprobe_path,
        "-v",
        "error",
        "-show_format",
        "-show_streams",
        "-of",
        "json",
        str(target),
    ]
    try:
        result = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            check=True,
            **_subprocess_kwargs(),
        )
    except subprocess.CalledProcessError as exc:
        err = exc.stderr.strip() or str(exc)
        raise VideoEngineError(f"Gagal membaca metadata video: {err}") from exc

    return json.loads(result.stdout)


def extract_specs(probe_data: dict[str, Any]) -> dict[str, Any]:
    """Extract normalized technical specifications from ffprobe JSON."""
    fmt = probe_data.get("format", {})
    streams = probe_data.get("streams", [])

    video_stream = next((s for s in streams if s.get("codec_type") == "video"), {})
    audio_stream = next((s for s in streams if s.get("codec_type") == "audio"), {})

    size_bytes = int(fmt.get("size", 0)) if fmt.get("size") else 0
    duration_sec = float(fmt.get("duration", 0)) if fmt.get("duration") else 0.0
    size_mb = size_bytes / (1024 * 1024)

    r_fps = _format_fps(video_stream.get("r_frame_rate"))
    avg_fps = _format_fps(video_stream.get("avg_frame_rate"))
    fps_display = r_fps if r_fps == avg_fps else f"{r_fps} (avg {avg_fps})"

    return {
        "duration_sec": duration_sec,
        "file_size_bytes": size_bytes,
        "file_size_display": f"{size_mb:.2f} MB ({size_bytes:,} bytes)" if size_bytes else "N/A",
        "container_format": fmt.get("format_name", "N/A"),
        "container_duration": f"{duration_sec:.3f} s ({format_duration(duration_sec)})" if duration_sec else "N/A",
        "overall_bitrate": f"{int(fmt['bit_rate']):,} bps" if fmt.get("bit_rate") else "N/A",
        "video_codec": f"{video_stream.get('codec_name', 'N/A')} ({video_stream.get('codec_long_name', 'N/A')})",
        "video_profile": video_stream.get("profile", "N/A"),
        "video_resolution": f"{video_stream.get('width', 'N/A')}x{video_stream.get('height', 'N/A')}",
        "video_aspect_ratio": f"DAR {video_stream.get('display_aspect_ratio', 'N/A')} (SAR {video_stream.get('sample_aspect_ratio', 'N/A')})",
        "video_frame_rate": fps_display,
        "video_pix_fmt": video_stream.get("pix_fmt", "N/A"),
        "video_colors": (
            f"Space: {video_stream.get('color_space', 'N/A')}, "
            f"Transfer: {video_stream.get('color_transfer', 'N/A')}, "
            f"Primaries: {video_stream.get('color_primaries', 'N/A')}"
        ),
        "video_bitrate": f"{int(video_stream['bit_rate']):,} bps" if video_stream.get("bit_rate") else "N/A",
        "video_duration": f"{float(video_stream['duration']):.3f} s" if video_stream.get("duration") else "N/A",
        "video_frame_count": video_stream.get("nb_frames", "N/A"),
        "audio_codec": f"{audio_stream.get('codec_name', 'N/A')} ({audio_stream.get('codec_long_name', 'N/A')})",
        "audio_profile": audio_stream.get("profile", "N/A"),
        "audio_sample_rate": f"{audio_stream.get('sample_rate', 'N/A')} Hz",
        "audio_channels": f"{audio_stream.get('channels', 'N/A')} ({audio_stream.get('channel_layout', 'N/A')})",
        "audio_bitrate": f"{int(audio_stream['bit_rate']):,} bps" if audio_stream.get("bit_rate") else "N/A",
        "audio_duration": f"{float(audio_stream['duration']):.3f} s" if audio_stream.get("duration") else "N/A",
    }


def build_ffmpeg_command(
    ffmpeg_path: str,
    input_path: Path,
    output_path: Path,
    start_sec: float,
    end_sec: float | None = None,
    faststart: bool = True,
) -> list[str]:
    """Build lossless stream-copy FFmpeg command."""
    if start_sec < 0:
        raise VideoEngineError("Waktu mulai tidak boleh negatif.")
    if end_sec is not None and end_sec <= start_sec:
        raise VideoEngineError("Waktu selesai harus lebih besar dari waktu mulai.")

    cmd = [
        ffmpeg_path,
        "-y",
        "-ss",
        f"{start_sec:.3f}",
        "-i",
        str(input_path),
    ]
    if end_sec is not None:
        cmd.extend(["-t", f"{end_sec - start_sec:.3f}"])

    cmd.extend(["-c:v", "copy", "-c:a", "copy"])
    if faststart:
        cmd.extend(["-movflags", "+faststart"])
    cmd.append(str(output_path))
    return cmd


def trim_video(
    ffmpeg_path: str,
    ffprobe_path: str,
    input_path: str | Path,
    output_path: str | Path,
    start_time: str,
    end_time: str | None = None,
    faststart: bool = True,
) -> TrimResult:
    """Execute lossless stream-copy trim and return before/after specs."""
    src = Path(input_path)
    dst = Path(output_path)

    if not src.is_file():
        raise VideoEngineError(f"File input tidak ditemukan: {src}")
    if src.resolve() == dst.resolve():
        raise VideoEngineError("File output tidak boleh sama dengan file input.")

    start_sec = parse_timestamp(start_time)
    end_sec = parse_timestamp(end_time) if end_time and end_time.strip() else None

    orig_probe = probe_file(ffprobe_path, src)
    orig_specs = extract_specs(orig_probe)

    if orig_specs["duration_sec"] > 0 and start_sec >= orig_specs["duration_sec"]:
        raise VideoEngineError(
            f"Waktu mulai ({start_sec:.2f}s) melebihi durasi video ({orig_specs['duration_sec']:.2f}s)."
        )

    dst.parent.mkdir(parents=True, exist_ok=True)
    cmd = build_ffmpeg_command(
        ffmpeg_path=ffmpeg_path,
        input_path=src,
        output_path=dst,
        start_sec=start_sec,
        end_sec=end_sec,
        faststart=faststart,
    )

    t0 = time.perf_counter()
    proc = subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        **_subprocess_kwargs(),
    )
    elapsed = time.perf_counter() - t0

    if proc.returncode != 0:
        err = proc.stderr.strip() or f"FFmpeg exited with code {proc.returncode}"
        raise VideoEngineError(f"Proses FFmpeg gagal:\n{err}")

    out_probe = probe_file(ffprobe_path, dst)
    out_specs = extract_specs(out_probe)

    return TrimResult(
        output_path=dst,
        orig_specs=orig_specs,
        out_specs=out_specs,
        command=cmd,
        elapsed_sec=elapsed,
    )
