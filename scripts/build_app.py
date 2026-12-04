"""Build the O3in desktop app for the OS this runs on, and package it for release.

    pip install -e ".[build]"
    python scripts/fetch_ffmpeg.py     # optional: bundle ffmpeg (release builds do)
    python scripts/build_app.py

Results go to dist/release/. The names carry no version number, so the README's
"releases/latest/download/<name>" links always point at the newest release:
  macOS    O3in-macOS-AppleSilicon.dmg / O3in-macOS-Intel.dmg
  Windows  O3in-Windows-Setup.exe (needs Inno Setup) and O3in-Windows-Portable.zip
  Linux    O3in-Linux-x64.tar.gz / O3in-Linux-arm64.tar.gz
"""

import platform
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST, BUILD, RELEASE = ROOT / "dist", ROOT / "build", ROOT / "dist" / "release"
sys.path.insert(0, str(ROOT))
from o3in import __version__  # noqa: E402


def run(*cmd: str) -> None:
    print("+", " ".join(cmd))
    subprocess.run(cmd, check=True)


def arch() -> str:
    m = platform.machine().lower()
    return {"x86_64": "x64", "amd64": "x64", "aarch64": "arm64"}.get(m, m)


def pyinstaller() -> None:
    run(sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
        "--distpath", str(DIST), "--workpath", str(BUILD), str(ROOT / "packaging" / "o3in.spec"))


def package_macos() -> Path:
    app = DIST / "O3in.app"
    # Ad-hoc signature so Apple Silicon will run it. For public releases, sign with a
    # Developer ID and notarize instead (see README).
    run("codesign", "--force", "--deep", "--sign", "-", str(app))
    stage = BUILD / "dmg"
    shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir(parents=True)
    run("ditto", str(app), str(stage / "O3in.app"))
    (stage / "Applications").symlink_to("/Applications")
    out = RELEASE / f"O3in-macOS-{'AppleSilicon' if arch() == 'arm64' else 'Intel'}.dmg"
    out.unlink(missing_ok=True)
    run("hdiutil", "create", "-volname", "O3in", "-srcfolder", str(stage), "-fs", "HFS+",
        "-format", "ULMO", "-ov", str(out))
    return out


def package_windows() -> list[Path]:
    folder = DIST / "O3in"
    portable = RELEASE / "O3in-Windows-Portable.zip"
    with zipfile.ZipFile(portable, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for p in folder.rglob("*"):
            z.write(p, Path("O3in") / p.relative_to(folder))
    outs = [portable]
    iscc = shutil.which("iscc") or next((str(p) for p in Path("C:/Program Files (x86)").glob("Inno Setup*/ISCC.exe")), None)
    if iscc:
        run(iscc, f"/DAppVersion={__version__}", f"/DSourceDir={folder}", f"/DOutputDir={RELEASE}",
            "/DOutputName=O3in-Windows-Setup", str(ROOT / "packaging" / "windows" / "o3in.iss"))
        outs.append(RELEASE / "O3in-Windows-Setup.exe")
    else:
        print("Inno Setup not found: made the portable .zip only.")
    return outs


def package_linux() -> Path:
    folder = DIST / "o3in"
    for name in ("o3in.desktop", "install.sh"):
        shutil.copy2(ROOT / "packaging" / "linux" / name, folder / name)
    shutil.copy2(ROOT / "packaging" / "icons" / "o3in-256.png", folder / "o3in.png")
    (folder / "install.sh").chmod(0o755)
    out = RELEASE / f"O3in-Linux-{arch()}.tar.gz"
    with tarfile.open(out, "w:gz", compresslevel=9) as t:
        t.add(folder, arcname="o3in")
    return out


def main() -> int:
    RELEASE.mkdir(parents=True, exist_ok=True)
    if not any((ROOT / "packaging" / "bin").glob("ffmpeg*")):
        print("Note: no ffmpeg in packaging/bin; the app will use the ffmpeg installed on each computer.")
    pyinstaller()
    if sys.platform == "darwin":
        outs = [package_macos()]
    elif sys.platform == "win32":
        outs = package_windows()
    else:
        outs = [package_linux()]
    for o in outs:
        print(f"Built {o.relative_to(ROOT)}  ({o.stat().st_size / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
