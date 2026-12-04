"""Download static ffmpeg + ffprobe for this OS into packaging/bin, so the app can bundle them.

Used by the release builds (CI). Local builds can skip it: the app then uses an ffmpeg
that's already installed (Homebrew, winget, apt...).
    python scripts/fetch_ffmpeg.py
Sources (GPL builds, matching O3in's GPL-3.0 licence):
  macOS          https://ffmpeg.martin-riedl.de  (static, arm64 / x86_64)
  Windows, Linux https://github.com/BtbN/FFmpeg-Builds  (static, x64)
"""

import io
import platform
import stat
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path

BIN = Path(__file__).resolve().parent.parent / "packaging" / "bin"
BTBN = "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/"


def fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "o3in-build"})
    with urllib.request.urlopen(req, timeout=300) as r:
        return r.read()


def keep(name: str, data: bytes) -> None:
    out = BIN / name
    out.write_bytes(data)
    out.chmod(out.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    print(f"  {out.relative_to(BIN.parent.parent)}  {len(data) / 1e6:.1f} MB")


def main() -> int:
    BIN.mkdir(parents=True, exist_ok=True)
    system, machine = platform.system(), platform.machine().lower()
    if system == "Darwin":
        arch = "arm64" if machine in ("arm64", "aarch64") else "amd64"
        for tool in ("ffmpeg", "ffprobe"):
            z = zipfile.ZipFile(io.BytesIO(fetch(f"https://ffmpeg.martin-riedl.de/redirect/latest/macos/{arch}/release/{tool}.zip")))
            keep(tool, z.read(next(n for n in z.namelist() if Path(n).name == tool)))
    elif system == "Windows":
        z = zipfile.ZipFile(io.BytesIO(fetch(BTBN + "ffmpeg-master-latest-win64-gpl.zip")))
        for tool in ("ffmpeg.exe", "ffprobe.exe"):
            keep(tool, z.read(next(n for n in z.namelist() if n.endswith("/bin/" + tool))))
    elif system == "Linux":
        arch = "linuxarm64" if machine in ("arm64", "aarch64") else "linux64"
        t = tarfile.open(fileobj=io.BytesIO(fetch(BTBN + f"ffmpeg-master-latest-{arch}-gpl.tar.xz")), mode="r:xz")
        for tool in ("ffmpeg", "ffprobe"):
            m = next(m for m in t.getmembers() if m.name.endswith("/bin/" + tool))
            keep(tool, t.extractfile(m).read())
    else:
        print(f"No ffmpeg source configured for {system}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
