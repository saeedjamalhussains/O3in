"""In-app updates from O3in's own GitHub releases.

O3in asks GitHub for the latest release when it opens and then every hour (only that one
request: no identifiers, no usage data). When a newer version exists, the app shows one Update
button. Only on that click does it download the file for this computer, check it against the
release's SHA256SUMS.txt, test-run the new version, wait for running downloads to finish, and
swap it in and restart. Where this copy can't replace itself, the button downloads the right
file for this computer instead.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

from . import __version__, runtime

REPO = "saeedjamalhussains/O3in"
LATEST_API = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPO}/releases/latest"
DOWNLOAD_PREFIX = f"https://github.com/{REPO}/releases/download/"
CHECK_EVERY = 3600
STAGING = ".O3in-update"


def parse_version(v: str) -> tuple[int, ...]:
    """'v0.1.10' -> (0, 1, 10); anything unreadable sorts lowest."""
    nums = []
    for part in str(v).lstrip("vV").split("+")[0].split("-")[0].split("."):
        if not part.isdigit():
            return ()
        nums.append(int(part))
    return tuple(nums)


def newer(latest: str, current: str = __version__) -> bool:
    a, b = parse_version(latest), parse_version(current)
    return bool(a) and bool(b) and a > b


def install_kind(exe: Path | None = None) -> str | None:
    """How this copy of O3in was installed, which decides how it updates. None = can't self-update
    (running from source: update with git/pip instead)."""
    if not runtime.frozen():
        return None
    exe = Path(exe or sys.executable).resolve()
    if sys.platform == "darwin":
        return "mac_app" if exe.parents[2].suffix == ".app" else None
    if os.name == "nt":
        return "windows_installer" if any(exe.parent.glob("unins*.exe")) else "windows_portable"
    return "linux_folder"


def asset_name(kind: str | None, machine: str | None = None) -> str | None:
    machine = (machine or platform.machine()).lower()
    return {
        "mac_app": f"O3in-macOS-{'AppleSilicon' if machine in ('arm64', 'aarch64') else 'Intel'}.dmg",
        "windows_installer": "O3in-Windows-Setup.exe",
        "windows_portable": "O3in-Windows-Portable.zip",
        "linux_folder": "O3in-Linux-x64.tar.gz" if machine in ("x86_64", "amd64") else None,
    }.get(kind or "")


def _inside(path: Path, folder: str | Path) -> bool:
    try:
        path.relative_to(Path(folder).resolve())
        return True
    except ValueError:
        return False


def blocked_reason(kind: str | None, exe: Path | None = None, temp: str | None = None) -> str | None:
    """Why this copy can't replace itself, in words for the person; None when it can.
    The same check on every system: O3in opened from somewhere temporary (a disk image, a .zip
    opened without unzipping, a temporary folder) or from a folder it may not change."""
    if not kind:
        return None
    exe = Path(exe or sys.executable).resolve()
    if kind in ("windows_portable", "linux_folder") and _inside(exe, temp or tempfile.gettempdir()):
        return ("Unzip O3in into a folder of its own (for example Documents\\O3in) and open it from there, "
                "or use the installer. Then it can update itself." if kind == "windows_portable" else
                "Install O3in with install.sh, or move its folder out of the temporary folder. Then it can update itself.")
    if kind == "mac_app":
        app = exe.parents[2]
        if "AppTranslocation" in app.parts or app.parts[1:2] == ("Volumes",):
            return "Move O3in to your Applications folder and open it from there. Then it can update itself."
        target = app.parent
    elif kind == "windows_installer":
        return None  # the installer replaces it
    else:
        target = exe.parent.parent
    if not os.access(target, os.W_OK):
        return f"O3in doesn't have permission to replace itself in {target}."
    return None


def _ssl_context():
    import ssl
    try:
        import certifi  # the packaged app has no access to the system's certificate store on macOS
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def _open(url: str, timeout: int = 30):
    if not url.startswith("https://"):
        raise ValueError("updates are only fetched over HTTPS")
    req = urllib.request.Request(url, headers={"User-Agent": f"O3in/{__version__}",
                                               "Accept": "application/vnd.github+json, */*"})
    return urllib.request.urlopen(req, timeout=timeout, context=_ssl_context())


def latest_release() -> dict:
    with _open(LATEST_API, timeout=15) as r:
        rel = json.loads(r.read(2_000_000))
    assets = {a["name"]: a for a in rel.get("assets", [])
              if str(a.get("browser_download_url", "")).startswith(DOWNLOAD_PREFIX)}
    return {"version": str(rel.get("tag_name", "")).lstrip("vV"), "page": rel.get("html_url") or RELEASES_PAGE,
            "assets": assets}


def published_sha256(sums: str, name: str) -> str | None:
    for line in sums.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1].lstrip("*") == name and len(parts[0]) == 64:
            return parts[0].lower()
    return None


class Updater:
    """The update state the interface shows, plus the background check and install."""

    def __init__(self, enabled=lambda: True, quit_app=None, busy=lambda: 0, updated_from: str | None = None):
        self.enabled = enabled
        self.busy = busy  # how many downloads are running; the restart waits for them
        self.quit_app = quit_app or (lambda: os._exit(0))
        self.kind = install_kind()
        self._lock = threading.Lock()
        self._release: dict | None = None
        self._last_check = 0.0
        self._restart_now = threading.Event()
        self.state = {"status": "idle", "current": __version__, "latest": None, "page": RELEASES_PAGE,
                      "can_install": False, "download_url": None, "blocked": None, "size": None,
                      "progress": None, "waiting": 0, "error": None, "updated_from": updated_from}

    def _set(self, **kw) -> None:
        with self._lock:
            self.state.update(kw)

    def snapshot(self) -> dict:
        with self._lock:
            return {**self.state, "auto": bool(self.enabled())}

    # ------------------------------------------------------------------ check
    def check(self, force: bool = False) -> dict:
        if self.state["status"] in ("downloading", "installing", "waiting", "restarting"):
            return self.snapshot()
        if not force and (not self.enabled() or time.time() - self._last_check < CHECK_EVERY):
            return self.snapshot()
        self._last_check = time.time()
        self._set(status="checking", error=None)
        try:
            rel = latest_release()
        except Exception as e:  # offline, GitHub busy...: try again at the next check
            self._set(status="error", error=f"Couldn't check for updates ({type(e).__name__}).")
            return self.snapshot()
        self._release = rel
        if not newer(rel["version"]):
            self._set(status="current", latest=rel["version"], page=rel["page"])
            return self.snapshot()
        name = asset_name(self.kind) or self._manual_asset()
        asset = rel["assets"].get(name or "")
        blocked = blocked_reason(self.kind) if asset else (
            "This computer doesn't get automatic updates yet. Get the new version from the download page."
            if runtime.frozen() else None)
        self._set(status="available", latest=rel["version"], page=rel["page"],
                  can_install=bool(self.kind and asset and not blocked and "SHA256SUMS.txt" in rel["assets"]),
                  blocked=blocked, download_url=asset["browser_download_url"] if asset else rel["page"],
                  size=asset.get("size") if asset else None)
        return self.snapshot()

    def _manual_asset(self) -> str | None:
        """The file to offer for a manual update (running from source: none, use the page)."""
        if not runtime.frozen():
            return None
        if sys.platform == "darwin":
            return asset_name("mac_app")
        return asset_name("windows_installer" if os.name == "nt" else "linux_folder")

    def seen(self) -> dict:
        """The person closed the "updated" note."""
        self._set(updated_from=None)
        return self.snapshot()

    def restart_now(self) -> dict:
        """Don't wait for running downloads (they stop, and can be added again)."""
        self._restart_now.set()
        return self.snapshot()

    def run_background(self) -> None:
        def loop():
            time.sleep(3)  # let the window open first
            while True:
                self.check()
                time.sleep(600)
        threading.Thread(target=loop, name="o3in-update-check", daemon=True).start()

    # ---------------------------------------------------------------- install
    def start_install(self) -> dict:
        snap = self.snapshot()
        if snap["status"] != "available" or not snap["can_install"]:
            return snap
        self._set(status="downloading", progress=0, error=None)
        threading.Thread(target=self._install, name="o3in-update", daemon=True).start()
        return self.snapshot()

    def _install(self) -> None:
        rel, name = self._release or {}, asset_name(self.kind)
        work = Path(tempfile.mkdtemp(prefix="o3in-update-"))
        try:
            with _open(rel["assets"]["SHA256SUMS.txt"]["browser_download_url"]) as r:
                want = published_sha256(r.read(200_000).decode("utf-8", "replace"), name)
            if not want:
                raise RuntimeError(f"{name} isn't listed in the release checksums")
            file = work / name
            self._download(rel["assets"][name]["browser_download_url"], file, want)
            self._set(status="installing", progress=None)
            launch = PREPARE[self.kind](file, work, rel["version"])
            # Ready. Restart when the downloads that are running have finished.
            while (n := self.busy()) and not self._restart_now.is_set():
                self._set(status="waiting", waiting=n)
                self._restart_now.wait(1)
            self._set(status="restarting", waiting=0)
            launch()
            time.sleep(1.5)  # let the interface show "Restarting…"
            self.quit_app()
        except Exception as e:
            shutil.rmtree(work, ignore_errors=True)
            self._set(status="available", progress=None,
                      error=f"The update couldn't be installed: {e}. You can download it from the releases page.")

    def _download(self, url: str, dest: Path, sha256: str) -> None:
        h = hashlib.sha256()
        with _open(url, timeout=60) as r, dest.open("wb") as f:
            total = int(r.headers.get("Content-Length") or 0) or None
            done = 0
            while chunk := r.read(1 << 20):
                f.write(chunk)
                h.update(chunk)
                done += len(chunk)
                if total:
                    self._set(progress=round(done * 100 / total))
        if h.hexdigest() != sha256:
            dest.unlink(missing_ok=True)
            raise RuntimeError("the download didn't match its published checksum")


# ---------------------------------------------------------------- per system
def _check_new_version(exe: Path, version: str) -> None:
    """Run the downloaded O3in once before replacing anything."""
    out = subprocess.run([str(exe), "--version"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
                         **runtime.no_window()).stdout
    if version not in out:
        raise RuntimeError("the new version didn't start correctly")


def _detach(cmd: list[str]) -> None:
    kw = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if os.name == "nt":
        kw["creationflags"] = (subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
                               | getattr(subprocess, "CREATE_NO_WINDOW", 0))
    else:
        kw["start_new_session"] = True
        env = dict(os.environ)
        runtime.use_system_libraries(env)  # the helper and the restarted app get a clean environment
        kw["env"] = env
    subprocess.Popen(cmd, **kw)


_SWAP_SH = """#!/bin/sh
# O3in update: wait for the old version to quit, swap in the new one, start it.
while kill -0 {pid} 2>/dev/null; do sleep 0.3; done
old="$1.old"; rm -rf "$old"
if mv "$1" "$old" && mv "$2" "$1"; then rm -rf "$old"; else [ -e "$old" ] && [ ! -e "$1" ] && mv "$old" "$1"; fi
{start}
rm -rf "$3"
"""


def _prepare_mac(dmg: Path, work: Path, version: str):
    app = Path(sys.executable).resolve().parents[2]
    staging = app.parent / STAGING
    if not os.access(app.parent, os.W_OK):
        raise RuntimeError(f"O3in can't write to {app.parent}")
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir()
    mnt = work / "mnt"
    subprocess.run(["hdiutil", "attach", "-nobrowse", "-readonly", "-noautoopen", "-mountpoint", str(mnt),
                    str(dmg)], check=True, capture_output=True, timeout=300)
    try:
        subprocess.run(["ditto", str(mnt / "O3in.app"), str(staging / "O3in.app")], check=True, timeout=600)
    finally:
        subprocess.run(["hdiutil", "detach", "-quiet", str(mnt)], capture_output=True, timeout=120)
    new = staging / "O3in.app"
    _check_new_version(new / "Contents" / "MacOS" / "O3in", version)
    script = work / "swap.sh"
    script.write_text(_SWAP_SH.format(pid=os.getpid(), start='open "$1"'))
    return lambda: _detach(["/bin/sh", str(script), str(app), str(new), str(staging), str(work)])


def _prepare_folder(archive: Path, work: Path, version: str):
    """Windows portable and Linux: replace the folder O3in runs from."""
    folder = Path(sys.executable).resolve().parent
    staging = folder.parent / STAGING
    if not os.access(folder.parent, os.W_OK):
        raise RuntimeError(f"O3in can't write to {folder.parent}")
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir()
    if archive.suffix == ".zip":
        import zipfile
        with zipfile.ZipFile(archive) as z:
            z.extractall(staging)  # zipfile drops absolute paths and ".." parts
    else:
        import tarfile
        with tarfile.open(archive) as t:
            t.extractall(staging, filter="data")
    new = next(p for p in staging.iterdir() if p.is_dir())
    exe = new / Path(sys.executable).name
    _check_new_version(exe, version)
    if os.name == "nt":
        q = lambda p: str(p).replace("'", "''")  # PowerShell single-quoted string
        script = work / "swap.ps1"
        script.write_text(f"""
Wait-Process -Id {os.getpid()} -ErrorAction SilentlyContinue
Start-Sleep -Milliseconds 500
$app = '{q(folder)}'; $new = '{q(new)}'; $old = "$app.old"
if (Test-Path $old) {{ Remove-Item $old -Recurse -Force }}
try {{ Move-Item $app $old; Move-Item $new $app; Remove-Item $old -Recurse -Force -ErrorAction SilentlyContinue }}
catch {{ if ((Test-Path $old) -and -not (Test-Path $app)) {{ Move-Item $old $app }} }}
Start-Process (Join-Path $app '{q(exe.name)}')
Remove-Item '{q(staging)}' -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item '{q(work)}' -Recurse -Force -ErrorAction SilentlyContinue
""", "utf-8")
        return lambda: _detach(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                                "-WindowStyle", "Hidden", "-File", str(script)])
    script = work / "swap.sh"
    script.write_text(_SWAP_SH.format(pid=os.getpid(), start=f'nohup "$1/{exe.name}" >/dev/null 2>&1 &'))
    return lambda: _detach(["/bin/sh", str(script), str(folder), str(new), str(staging)])


def _prepare_installer(setup: Path, work: Path, version: str):
    # The installer closes O3in, installs over it, and starts the new version (see o3in.iss).
    return lambda: _detach([str(setup), "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS"])


PREPARE = {"mac_app": _prepare_mac, "windows_portable": _prepare_folder,
           "linux_folder": _prepare_folder, "windows_installer": _prepare_installer}
