# PyInstaller recipe for the O3in desktop app (macOS .app, Windows and Linux folders).
# Build with:  python scripts/build_app.py   (it fetches nothing; put ffmpeg/ffprobe in
# packaging/bin first to bundle them, otherwise the app uses an ffmpeg already installed).
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).parent
sys.path.insert(0, str(ROOT))
from o3in import __version__  # noqa: E402

ICONS = ROOT / "packaging" / "icons"
BIN, LIB = ROOT / "packaging" / "bin", ROOT / "packaging" / "lib"
# ffmpeg/ffprobe plus, for the smaller "shared" builds, their libraries (DLLs beside them on
# Windows; .so files in lib/ on Linux, found through LD_LIBRARY_PATH set by o3in.runtime).
tools = [(str(p), "bin") for p in BIN.glob("*")
         if p.is_file() and (p.name.split(".")[0] in ("ffmpeg", "ffprobe") or p.suffix.lower() == ".dll")]
tools += [(str(p), "lib") for p in LIB.glob("*.so*") if p.is_file()]

a = Analysis(
    [str(ROOT / "packaging" / "launcher.py")],
    pathex=[str(ROOT)],
    binaries=tools,
    datas=[(str(ROOT / "o3in" / "web" / "index.html"), "o3in/web")],
    # Both extractors load their site modules by name at run time.
    hiddenimports=collect_submodules("yt_dlp") + collect_submodules("gallery_dl") + ["o3in.cli"],
    excludes=["tkinter", "_tkinter", "pytest", "PIL", "numpy", "IPython", "setuptools", "pip"],
    noarchive=False,
    optimize=1,
)
pyz = PYZ(a.pure)
name = "o3in" if sys.platform.startswith("linux") else "O3in"
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name=name,
    console=False,  # a windowed app; `O3in get <url>` from a terminal still prints normally on macOS/Linux
    icon=str(ICONS / ("o3in.ico" if sys.platform == "win32" else "o3in.icns" if sys.platform == "darwin" else "o3in.png")),
    upx=False,
    strip=sys.platform.startswith("linux"),
    argv_emulation=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name=name, upx=False, strip=sys.platform.startswith("linux"))

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="O3in.app",
        icon=str(ICONS / "o3in.icns"),
        bundle_identifier="org.o3in.O3in",
        version=__version__,
        info_plist={
            "CFBundleName": "O3in",
            "CFBundleDisplayName": "O3in",
            "CFBundleShortVersionString": __version__,
            "CFBundleVersion": __version__,
            "LSMinimumSystemVersion": "11.0",
            "NSHighResolutionCapable": True,
            "LSApplicationCategoryType": "public.app-category.utilities",
            "NSHumanReadableCopyright": "GPL-3.0-or-later",
        },
    )
