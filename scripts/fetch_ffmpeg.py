"""Download static ffmpeg + ffprobe, and Deno, for this OS into packaging/bin, so the app can bundle them.

Used by the release builds (CI). Local builds can skip it: the app then uses an ffmpeg
that's already installed (Homebrew, winget, apt...).
    python scripts/fetch_ffmpeg.py
Every download is checked against the SHA-256 checksum its publisher lists.
Sources (GPL builds, matching O3in's GPL-3.0 licence):
  macOS          https://ffmpeg.martin-riedl.de  (static, arm64 / x86_64)
  Windows, Linux https://github.com/BtbN/FFmpeg-Builds  (static, x64)
  Deno (MIT)     https://github.com/denoland/deno/releases  (yt-dlp runs YouTube's JavaScript with it)
"""

import hashlib
import io
import platform
import re
import stat
import sys
import tarfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

BIN = Path(__file__).resolve().parent.parent / "packaging" / "bin"
BTBN = "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/"
UA = "o3in-build"


def _retry(what: str, attempt_fn):
    """Run attempt_fn, trying again on network hiccups and server errors (not on 4xx)."""
    for attempt in range(1, 6):
        try:
            return attempt_fn()
        except urllib.error.HTTPError as e:
            if e.code < 500 and e.code != 429 or attempt == 5:
                raise
            err = e
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
            if attempt == 5:
                raise
            err = e
        print(f"  {what} failed ({err}); trying again in {attempt * 5} seconds (attempt {attempt} of 5)")
        time.sleep(attempt * 5)


def fetch(url: str, want_sha256: str | None = None) -> bytes:
    def once() -> bytes:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=300) as r:
            return r.read()
    data = _retry(f"download of {url}", once)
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
    def once() -> str:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        try:
            with urllib.request.build_opener(_NoRedirect).open(req, timeout=60) as r:
                return r.geturl()
        except urllib.error.HTTPError as e:
            if e.code in (301, 302, 303, 307, 308) and e.headers.get("Location"):
                return urllib.parse.urljoin(url, e.headers["Location"])
            raise
    return _retry(f"lookup of {url}", once)


def published_sha256(sums_url: str, filename: str) -> str:
    for line in fetch(sums_url).decode().splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[-1].lstrip("*") == filename:
            return parts[0]
    raise SystemExit(f"{filename} is not listed in {sums_url}")


def keep(name: str, data: bytes) -> None:
    out = BIN / name
    out.write_bytes(data)
    out.chmod(out.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    print(f"  {out.relative_to(BIN.parent.parent)}  {len(data) / 1e6:.1f} MB")


DENO_TARGETS = {("Darwin", "arm64"): "aarch64-apple-darwin", ("Darwin", "x86_64"): "x86_64-apple-darwin",
                ("Windows", "amd64"): "x86_64-pc-windows-msvc", ("Linux", "x86_64"): "x86_64-unknown-linux-gnu",
                ("Linux", "aarch64"): "aarch64-unknown-linux-gnu"}


def fetch_deno(system: str, machine: str) -> None:
    target = DENO_TARGETS.get((system, {"aarch64": "arm64"}.get(machine, machine) if system == "Darwin" else machine))
    if not target:
        raise SystemExit(f"No Deno build for {system} {machine}")
    # Pin the release first, so the program and its checksum come from the same version.
    tag = redirect_target("https://github.com/denoland/deno/releases/latest").rstrip("/").rsplit("/", 1)[-1]
    base = f"https://github.com/denoland/deno/releases/download/{tag}/deno-{target}.zip"
    print(f"  deno {tag}")
    sha = sha256_from(fetch(base + ".sha256sum").decode("utf-8", "replace"))
    z = zipfile.ZipFile(io.BytesIO(fetch(base, sha)))
    exe = "deno.exe" if system == "Windows" else "deno"
    keep(exe, z.read(exe))


def sha256_from(text: str) -> str:
    """The SHA-256 in a checksum file. Deno's are `<hash>  <file>` on macOS and Linux, but a
    PowerShell Get-FileHash table (uppercase) on Windows."""
    m = re.search(r"(?<![0-9A-Fa-f])[0-9A-Fa-f]{64}(?![0-9A-Fa-f])", text)
    if not m:
        raise SystemExit("No SHA-256 found in the checksum file")
    return m.group(0).lower()


def main() -> int:
    BIN.mkdir(parents=True, exist_ok=True)
    system, machine = platform.system(), platform.machine().lower()
    fetch_deno(system, machine)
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
        # Single-file ("static") builds: measured smaller once packaged than the "shared" ones.
        name = "ffmpeg-master-latest-win64-gpl.zip"
        z = zipfile.ZipFile(io.BytesIO(fetch(BTBN + name, published_sha256(BTBN + "checksums.sha256", name))))
        for tool in ("ffmpeg.exe", "ffprobe.exe"):
            keep(tool, z.read(next(n for n in z.namelist() if n.endswith("/bin/" + tool))))
    elif system == "Linux":
        arch = "linuxarm64" if machine in ("arm64", "aarch64") else "linux64"
        name = f"ffmpeg-master-latest-{arch}-gpl.tar.xz"
        t = tarfile.open(fileobj=io.BytesIO(fetch(BTBN + name, published_sha256(BTBN + "checksums.sha256", name))), mode="r:xz")
        for tool in ("ffmpeg", "ffprobe"):
            m = next(m for m in t.getmembers() if m.name.endswith("/bin/" + tool))
            keep(tool, t.extractfile(m).read())
    else:
        print(f"No ffmpeg source configured for {system}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
