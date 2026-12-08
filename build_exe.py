"""Build standalone AlapHD.exe using PyInstaller."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def main() -> None:
    root = Path(__file__).resolve().parent
    app_entry = root / "app.py"
    bin_dir = root / "bin"

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--windowed",
        "--name",
        "AlapHD",
    ]

    for tool in ("ffmpeg.exe", "ffprobe.exe"):
        candidate = bin_dir / tool
        if candidate.is_file():
            cmd.extend(["--add-binary", f"{candidate};bin"])

    cmd.append(str(app_entry))
    print("Running:", " ".join(cmd))
    subprocess.run(cmd, check=True)


if __name__ == "__main__":
    main()
