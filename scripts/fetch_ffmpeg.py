"""Download static ffmpeg + ffprobe for this OS into packaging/bin, so the app can bundle them.

Used by the release builds (CI). Local builds can skip it: the app then uses an ffmpeg
that's already installed (Homebrew, winget, apt...).
    python scripts/fetch_ffmpeg.py
Every download is checked against the SHA-256 checksum its publisher lists.
Sources (GPL builds, matching O3in's GPL-3.0 licence):
  macOS          https://ffmpeg.martin-riedl.de  (static, arm64 / x86_64)
  Windows, Linux https://github.com/BtbN/FFmpeg-Builds  (static, x64)
"""

import hashlib
import io
import platform
import re
import stat
import sys
import tarfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

BIN = Path(__file__).resolve().parent.parent / "packaging" / "bin"
LIB = BIN.parent / "lib"  # shared ffmpeg libraries (Linux)
BTBN = "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/"
UA = "o3in-build"


def fetch(url: str, want_sha256: str | None = None) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=300) as r:
        data = r.read()
    if want_sha256 is not None:
        got = hashlib.sha256(data).hexdigest()
        if got != want_sha256.lower():
            raise SystemExit(f"Checksum mismatch for {url}: expected {want_sha256}, got {got}")
        print(f"  verified sha256 of {url.rsplit('/', 1)[-1]}")
    return data


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def redirect_target(url: str) -> str:
    """Where a "latest" shortcut points, without downloading anything."""
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.build_opener(_NoRedirect).open(req, timeout=60) as r:
            return r.geturl()
    except urllib.error.HTTPError as e:
        if e.code in (301, 302, 303, 307, 308) and e.headers.get("Location"):
            return urllib.parse.urljoin(url, e.headers["Location"])
        raise


def published_sha256(sums_url: str, filename: str) -> str:
    for line in fetch(sums_url).decode().splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[-1].lstrip("*") == filename:
            return parts[0]
    raise SystemExit(f"{filename} is not listed in {sums_url}")


def keep(name: str, data: bytes, folder: Path | None = None) -> None:
    out = (folder or BIN) / name
    out.write_bytes(data)
    out.chmod(out.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    print(f"  {out.relative_to(BIN.parent.parent)}  {len(data) / 1e6:.1f} MB")


def main() -> int:
    BIN.mkdir(parents=True, exist_ok=True)
    LIB.mkdir(parents=True, exist_ok=True)
    system, machine = platform.system(), platform.machine().lower()
    if system == "Darwin":
        arch = "arm64" if machine in ("arm64", "aarch64") else "amd64"
        # The "latest release" shortcut exists for ffmpeg only; ffprobe of the same build sits beside it.
        base = redirect_target(f"https://ffmpeg.martin-riedl.de/redirect/latest/macos/{arch}/release/ffmpeg.zip").rsplit("/", 1)[0]
        print(f"  build: {base}")
        for tool in ("ffmpeg", "ffprobe"):
            sha = fetch(f"{base}/{tool}.zip.sha256").decode().split()[0]
            z = zipfile.ZipFile(io.BytesIO(fetch(f"{base}/{tool}.zip", sha)))
            keep(tool, z.read(next(n for n in z.namelist() if Path(n).name == tool)))
    elif system == "Windows":
        # "shared" builds: ffmpeg and ffprobe share one set of DLLs instead of each carrying
        # its own copy, which roughly halves the download.
        name = "ffmpeg-master-latest-win64-gpl-shared.zip"
        z = zipfile.ZipFile(io.BytesIO(fetch(BTBN + name, published_sha256(BTBN + "checksums.sha256", name))))
        for n in z.namelist():
            base = n.rsplit("/", 1)[-1]
            if "/bin/" in n and (base in ("ffmpeg.exe", "ffprobe.exe") or base.lower().endswith(".dll")):
                keep(base, z.read(n))
    elif system == "Linux":
        arch = "linuxarm64" if machine in ("arm64", "aarch64") else "linux64"
        name = f"ffmpeg-master-latest-{arch}-gpl-shared.tar.xz"
        t = tarfile.open(fileobj=io.BytesIO(fetch(BTBN + name, published_sha256(BTBN + "checksums.sha256", name))), mode="r:xz")
        members = {m.name: m for m in t.getmembers()}
        for m in members.values():
            if m.isfile() and m.name.endswith(("/bin/ffmpeg", "/bin/ffprobe")):
                keep(m.name.rsplit("/", 1)[-1], t.extractfile(m).read())
        # Keep each library once, under the name ffmpeg loads it by (e.g. libavcodec.so.62),
        # not also as libavcodec.so and libavcodec.so.62.x.y (symlinks to the same file).
        for m in members.values():
            base = m.name.rsplit("/", 1)[-1]
            if "/lib/" not in m.name or not re.fullmatch(r"lib[\w+-]+\.so\.\d+", base):
                continue
            real = m
            while real is not None and real.issym():
                real = members.get(m.name.rsplit("/", 1)[0] + "/" + real.linkname.rsplit("/", 1)[-1])
            if real is not None and real.isfile():
                keep(base, t.extractfile(real).read(), LIB)
    else:
        print(f"No ffmpeg source configured for {system}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
