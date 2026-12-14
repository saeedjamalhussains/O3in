"""Where O3in's helper tools live, for both the Python package and the packaged desktop app."""

from __future__ import annotations

import os
import sys
from pathlib import Path

# The packaged app runs gallery-dl by calling itself with this flag (there's no separate Python).
GALLERY_DL_FLAG = "--o3in-gallery-dl"


def android() -> bool:
    """True inside the Android app (Python runs in the app's own process; no subprocesses, no ffmpeg)."""
    return hasattr(sys, "getandroidapilevel") or "ANDROID_ROOT" in os.environ and "ANDROID_DATA" in os.environ


def frozen() -> bool:
    """True inside the packaged desktop app (PyInstaller)."""
    return bool(getattr(sys, "frozen", False))


def bundle_dir() -> Path | None:
    return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent)) if frozen() else None


def tool_dirs() -> list[Path]:
    """Folders to search for ffmpeg/ffprobe, best first: the app's own copies, then common install
    locations that apps started from the Dock/Start menu don't get on their PATH."""
    dirs: list[Path] = []
    if (b := bundle_dir()) is not None:
        dirs += [b / "bin", b]
    if sys.platform == "darwin":
        dirs += [Path("/opt/homebrew/bin"), Path("/usr/local/bin"), Path("/opt/local/bin")]
    elif os.name == "nt":
        dirs += [Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Links",
                 Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "ffmpeg" / "bin"]
    else:
        dirs += [Path.home() / ".local" / "bin", Path("/usr/local/bin"), Path("/snap/bin")]
    return [d for d in dirs if str(d) and d.is_dir()]


# Variables PyInstaller sets to point libraries at the app folder. On Linux the app uses the
# system's own GTK/WebKit (they aren't bundled), and other programs O3in starts (the browser,
# a file manager) must not load the app's libraries either.
_BUNDLE_ENV = ("LD_LIBRARY_PATH", "GI_TYPELIB_PATH", "GDK_PIXBUF_MODULE_FILE", "GDK_PIXBUF_MODULEDIR",
               "GTK_DATA_PREFIX", "GTK_EXE_PREFIX", "GTK_PATH", "GIO_MODULE_DIR", "GSETTINGS_SCHEMA_DIR",
               "XDG_DATA_DIRS", "FONTCONFIG_FILE", "FONTCONFIG_PATH")

# Release checks run the app with this flag to confirm the window engine loads.
CHECK_WINDOW_FLAG = "--o3in-check-window"


def use_system_libraries(env: dict | None = None, bundle: Path | None = None) -> None:
    """Remove the app folder from library search variables (Linux app only)."""
    env = os.environ if env is None else env
    bundle = bundle or bundle_dir()
    if bundle is None:
        return
    if "LD_LIBRARY_PATH_ORIG" in env:  # what the person had before the app started
        env["LD_LIBRARY_PATH"] = env.pop("LD_LIBRARY_PATH_ORIG")
    root = str(bundle)
    for name in _BUNDLE_ENV:
        if name not in env:
            continue
        kept = [p for p in env[name].split(os.pathsep) if p and not p.startswith(root)]
        if kept:
            env[name] = os.pathsep.join(kept)
        else:
            del env[name]


# Where distributions keep GObject type libraries (Debian/Ubuntu, Fedora/openSUSE, Arch).
TYPELIB_DIRS = ("/usr/lib/x86_64-linux-gnu/girepository-1.0", "/usr/lib64/girepository-1.0",
                "/usr/lib/girepository-1.0", "/usr/local/lib/girepository-1.0")


def add_system_typelibs(env: dict | None = None, dirs=TYPELIB_DIRS, fallback: Path | None = None) -> None:
    """The app carries its own libgirepository (newer distributions no longer install it), which
    only knows Debian's folder; list every system folder so it finds WebKit and GTK anywhere.
    The app's own type libraries come last, only for ones the system lacks (a minimal Fedora,
    for example, has no cairo-1.0)."""
    env = os.environ if env is None else env
    current = [p for p in env.get("GI_TYPELIB_PATH", "").split(os.pathsep) if p]
    extra = [d for d in [*dirs, str(fallback) if fallback else ""]
             if d and d not in current and os.path.isdir(d)]
    if current or extra:
        env["GI_TYPELIB_PATH"] = os.pathsep.join(current + extra)


def prepare_environment() -> None:
    """Put the tool folders on PATH so O3in, yt-dlp and gallery-dl all find the same ffmpeg."""
    if frozen() and sys.platform.startswith("linux"):
        use_system_libraries()
        add_system_typelibs(fallback=bundle_dir() / "gi_typelibs")
    current = os.environ.get("PATH", "").split(os.pathsep)
    extra = [str(d) for d in tool_dirs() if str(d) not in current]
    if extra:
        os.environ["PATH"] = os.pathsep.join(extra + [p for p in current if p])
    use_certificates()


def use_certificates(env: dict | None = None) -> None:
    """Give ffmpeg and ffprobe a list of trusted certificates. Ready-made ffmpeg builds use
    OpenSSL, which on macOS (and in packaged apps) can't see the system's certificates, so every
    https link fails with "certificate verify failed": stream downloads yt-dlp hands to ffmpeg,
    and reading a video's details from its link. Uses the same list as yt-dlp (certifi). A list the
    person set themselves is kept."""
    env = os.environ if env is None else env
    if android() or env.get("SSL_CERT_FILE"):
        return
    try:
        import certifi
    except ImportError:
        return
    path = certifi.where()
    if os.path.isfile(path):
        env["SSL_CERT_FILE"] = path


def check_window() -> int:
    """Entry point for CHECK_WINDOW_FLAG: load this system's window engine and report it
    (used by the release checks; does not open a window)."""
    prepare_environment()
    try:
        import importlib
        # (not `from webview import guilib`: the package has a variable of that name, set to None)
        lib = importlib.import_module("webview.guilib").initialize()
    except Exception as e:
        print(f"window: unavailable ({type(e).__name__}: {e})")
        return 1
    print(f"window: ok ({getattr(lib, '__name__', lib)})")
    return 0


def deno_path() -> str | None:
    """Deno runs YouTube's JavaScript for yt-dlp; the app carries its own copy."""
    import shutil
    return shutil.which("deno", path=os.pathsep.join([*map(str, tool_dirs()), os.environ.get("PATH", "")]))


def no_window() -> dict:
    """subprocess options that stop a console window flashing up on Windows."""
    if os.name == "nt":
        import subprocess
        return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
    return {}


def ensure_std_streams() -> None:
    """Windowed builds may start without stdout/stderr; use the inherited handles, or discard."""
    for name, fd in (("stdout", 1), ("stderr", 2)):
        if getattr(sys, name) is None:
            try:
                setattr(sys, name, open(fd, "w", encoding="utf-8", closefd=False))
            except OSError:
                setattr(sys, name, open(os.devnull, "w"))


def run_gallery_dl(argv: list[str]) -> int:
    """Entry point for GALLERY_DL_FLAG: behave exactly like the gallery-dl command."""
    import gallery_dl
    ensure_std_streams()
    for stream in (sys.stdout, sys.stderr):  # O3in reads this output as UTF-8 on every system
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            pass
    sys.argv = ["gallery-dl"] + argv
    return int(gallery_dl.main() or 0)
