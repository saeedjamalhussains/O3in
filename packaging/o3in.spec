# PyInstaller recipe for the O3in desktop app (macOS .app, Windows and Linux folders).
# Build with:  python scripts/build_app.py   (it fetches nothing; put ffmpeg/ffprobe in
# packaging/bin first to bundle them, otherwise the app uses an ffmpeg already installed).
import re
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_dynamic_libs, collect_data_files, collect_submodules

ROOT = Path(SPECPATH).parent
sys.path.insert(0, str(ROOT))
from o3in import __version__  # noqa: E402

ICONS = ROOT / "packaging" / "icons"
BIN = ROOT / "packaging" / "bin"
tools = [(str(p), "bin") for p in BIN.glob("*") if p.is_file() and p.name.split(".")[0] in ("ffmpeg", "ffprobe", "deno")]

a = Analysis(
    [str(ROOT / "packaging" / "launcher.py")],
    pathex=[str(ROOT)],
    # whisper.cpp's libraries (captions), where pywhispercpp is installed.
    binaries=tools + collect_dynamic_libs("pywhispercpp"),
    # yt-dlp's YouTube JavaScript solver (run with the bundled Deno).
    # The face and person finders for auto framing (YuNet, NanoDet) and, as a fallback, OpenCV's own Haar face finders.
    datas=[(str(ROOT / "o3in" / "web" / "index.html"), "o3in/web"),
           (str(ROOT / "o3in" / "models" / "face_detection_yunet_2023mar.onnx"), "o3in/models"),
           (str(ROOT / "o3in" / "models" / "LICENSE-yunet.txt"), "o3in/models"),
           (str(ROOT / "o3in" / "models" / "object_detection_nanodet_2022nov.onnx"), "o3in/models"),
           (str(ROOT / "o3in" / "models" / "LICENSE-nanodet.txt"), "o3in/models")] + collect_data_files("yt_dlp_ejs")
          + collect_data_files("cv2", includes=["data/haarcascade_frontalface_default.xml", "data/haarcascade_profileface.xml"]),
    # Both extractors load their site modules by name at run time.
    hiddenimports=collect_submodules("yt_dlp") + collect_submodules("gallery_dl") + collect_submodules("yt_dlp_ejs") + ["o3in.cli"]
                  + ["pywhispercpp.model", "pywhispercpp.constants", "pywhispercpp.utils", "_pywhispercpp"],
    excludes=["tkinter", "_tkinter", "pytest", "PIL", "IPython", "setuptools", "pip"],
    noarchive=False,
    optimize=1,
)
if sys.platform.startswith("linux"):
    # Use the system's own GTK, WebKit, fonts and icon themes. Bundling GTK/GLib from the build
    # machine (but not WebKit, which can't be bundled) mixes library versions and can crash the
    # window on newer distributions. Keep only what Python itself needs.
    # libgirepository-1.0 is kept too: newer distributions (Debian 13, Fedora 42) ship only version 2,
    # which the bundled PyGObject can't use. It reads the system's GTK/WebKit type libraries.
    KEEP = re.compile(r"^lib(python3|ssl|crypto|ffi|z|bz2|lzma|expat|sqlite3|mpdec|uuid|readline|ncursesw|tinfo|crypt|girepository-1\.0)\b")
    # gi_typelibs/ stays: O3in uses them only where the system has none (see runtime.add_system_typelibs).
    DROP_DATA = ("share/", "gio_modules/", "lib/gdk-pixbuf/", "etc/")
    a.binaries = [b for b in a.binaries if "/" in b[0] or not b[0].startswith("lib") or KEEP.match(b[0])]
    a.binaries = [b for b in a.binaries if not b[0].startswith(("gio_modules/", "lib/gdk-pixbuf/"))]
    a.datas = [d for d in a.datas if not d[0].startswith(DROP_DATA)]
    # GTK's type libraries refer to these basic ones. Distributions ship them in one package
    # (Debian: gir1.2-freedesktop, Fedora: gobject-introspection) that minimal installs lack, so
    # carry them as a fallback too.
    FREEDESKTOP = ("cairo-1.0", "fontconfig-2.0", "freetype2-2.0", "xlib-2.0", "xfixes-4.0", "xft-2.0",
                   "xrandr-1.3", "DBus-1.0", "DBusGLib-1.0", "GL-1.0", "Vulkan-1.0", "libxml2-2.0", "win32-1.0")
    have = {Path(d[0]).name for d in a.datas if d[0].startswith("gi_typelibs/")}
    for folder in ("/usr/lib/x86_64-linux-gnu/girepository-1.0", "/usr/lib/aarch64-linux-gnu/girepository-1.0",
                   "/usr/lib64/girepository-1.0", "/usr/lib/girepository-1.0"):
        for n in FREEDESKTOP:
            f = Path(folder) / f"{n}.typelib"
            if f.is_file() and f.name not in have:
                a.datas.append((f"gi_typelibs/{f.name}", str(f), "DATA"))
                have.add(f.name)
    missing = [n for n in ("cairo-1.0", "freetype2-2.0", "fontconfig-2.0", "xlib-2.0") if f"{n}.typelib" not in have]
    if missing:
        raise SystemExit(f"Install gir1.2-freedesktop on the build machine (missing: {', '.join(missing)}).")

version_info = None
if sys.platform == "win32":
    # Name, publisher and version in the .exe's Properties; Windows and antivirus tools trust
    # an executable that says what it is more than an anonymous one.
    from PyInstaller.utils.win32.versioninfo import (FixedFileInfo, StringFileInfo, StringStruct,
                                                      StringTable, VarFileInfo, VarStruct, VSVersionInfo)
    nums = tuple(([int(n) for n in re.findall(r"\d+", __version__)] + [0, 0, 0, 0])[:4])
    version_info = VSVersionInfo(
        ffi=FixedFileInfo(filevers=nums, prodvers=nums),
        kids=[StringFileInfo([StringTable("040904B0", [
            StringStruct("CompanyName", "O3in contributors"),
            StringStruct("FileDescription", "O3in media downloader"),
            StringStruct("FileVersion", __version__),
            StringStruct("InternalName", "O3in"),
            StringStruct("LegalCopyright", "GPL-3.0-or-later"),
            StringStruct("OriginalFilename", "O3in.exe"),
            StringStruct("ProductName", "O3in"),
            StringStruct("ProductVersion", __version__),
        ])]), VarFileInfo([VarStruct("Translation", [1033, 1200])])],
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
    version=version_info,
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
