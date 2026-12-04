"""Where O3in's helper tools live, for both the Python package and the packaged desktop app."""

from __future__ import annotations

import os
import sys
from pathlib import Path

# The packaged app runs gallery-dl by calling itself with this flag (there's no separate Python).
GALLERY_DL_FLAG = "--o3in-gallery-dl"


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


def prepare_environment() -> None:
    """Put the tool folders on PATH so O3in, yt-dlp and gallery-dl all find the same ffmpeg."""
    current = os.environ.get("PATH", "").split(os.pathsep)
    extra = [str(d) for d in tool_dirs() if str(d) not in current]
    if extra:
        os.environ["PATH"] = os.pathsep.join(extra + [p for p in current if p])
    b = bundle_dir()
    if b is not None and sys.platform.startswith("linux") and (b / "lib").is_dir():
        # The bundled ffmpeg uses shared libraries kept in lib/.
        libs = os.environ.get("LD_LIBRARY_PATH", "")
        os.environ["LD_LIBRARY_PATH"] = os.pathsep.join(p for p in (str(b / "lib"), libs) if p)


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
