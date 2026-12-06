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

import os
import platform
import shutil
import subprocess
import sys
import tarfile
import time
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


def sign_macos(app: Path) -> str | None:
    """Sign the app. With a Developer ID (MACOS_SIGN_IDENTITY) it gets the hardened runtime and a
    secure timestamp, which notarization requires; otherwise an ad-hoc signature, which runs on
    Apple Silicon but which Gatekeeper won't recognise. Returns the identity used, if any."""
    identity = os.environ.get("MACOS_SIGN_IDENTITY", "").strip()
    if not identity:
        run("codesign", "--force", "--deep", "--sign", "-", str(app))
        print("Signed ad-hoc only: macOS will ask people to approve O3in the first time (see docs/BUILDING.md).")
        return None
    entitlements = ROOT / "packaging" / "macos" / "entitlements.plist"
    # Inside out: every bundled library and tool first, then the app itself.
    main_exe = app / "Contents" / "MacOS" / "O3in"
    nested = [p for p in app.rglob("*")
              if p.is_file() and not p.is_symlink() and p != main_exe and _is_macho(p)]
    print(f"Signing {len(nested)} bundled libraries and tools")
    subprocess.run(["codesign", "--force", "--timestamp", "--options", "runtime",
                    "--entitlements", str(entitlements), "--sign", identity, *map(str, nested)], check=True)
    run("codesign", "--force", "--timestamp", "--options", "runtime",
        "--entitlements", str(entitlements), "--sign", identity, str(app))
    run("codesign", "--verify", "--deep", "--strict", "--verbose=2", str(app))
    return identity


def _is_macho(p: Path) -> bool:
    try:
        with p.open("rb") as f:
            magic = f.read(4)
    except OSError:
        return False
    return magic in (b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\xbe\xba\xfe\xca")


def notarize_macos(dmg: Path, identity: str) -> None:
    """Have Apple notarize the disk image and staple the ticket, so it opens with no warning,
    even offline. Needs APPLE_ID, APPLE_TEAM_ID and APPLE_APP_PASSWORD (an app-specific password)."""
    run("codesign", "--force", "--timestamp", "--sign", identity, str(dmg))
    creds = {k: os.environ.get(k, "").strip() for k in ("APPLE_ID", "APPLE_TEAM_ID", "APPLE_APP_PASSWORD")}
    if not all(creds.values()):
        print("Signed with a Developer ID but not notarized (APPLE_ID / APPLE_TEAM_ID / APPLE_APP_PASSWORD not set).")
        return
    print("+ xcrun notarytool submit ... --wait")
    subprocess.run(["xcrun", "notarytool", "submit", str(dmg), "--apple-id", creds["APPLE_ID"],
                    "--team-id", creds["APPLE_TEAM_ID"], "--password", creds["APPLE_APP_PASSWORD"],
                    "--wait", "--timeout", "30m"], check=True)
    run("xcrun", "stapler", "staple", str(dmg))
    run("spctl", "--assess", "--type", "open", "--context", "context:primary-signature", "-vv", str(dmg))


def package_macos() -> Path:
    app = DIST / "O3in.app"
    identity = sign_macos(app)
    stage = BUILD / "dmg"
    shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir(parents=True)
    run("ditto", str(app), str(stage / "O3in.app"))
    (stage / "Applications").symlink_to("/Applications")
    out = RELEASE / f"O3in-macOS-{'AppleSilicon' if arch() == 'arm64' else 'Intel'}.dmg"
    # hdiutil sometimes fails with "Resource busy" on build machines (Spotlight or XProtect
    # still holds the new files), so wait and try again a few times.
    for attempt in range(1, 6):
        out.unlink(missing_ok=True)
        try:
            run("hdiutil", "create", "-volname", "O3in", "-srcfolder", str(stage), "-fs", "HFS+",
                "-format", "ULMO", "-ov", str(out))
            break
        except subprocess.CalledProcessError:
            if attempt == 5:
                raise
            print(f"hdiutil failed (attempt {attempt} of 5); trying again in {attempt * 10} seconds")
            time.sleep(attempt * 10)
    if identity:
        notarize_macos(out, identity)
    return out


def windows_sign_args() -> list[str] | None:
    """signtool arguments when a code-signing certificate is configured, otherwise None.
    Either a .pfx certificate (WINDOWS_CERT_FILE + WINDOWS_CERT_PASSWORD) or Azure Trusted
    Signing (TRUSTED_SIGNING_DLIB + TRUSTED_SIGNING_METADATA, with the AZURE_* login variables)."""
    env = os.environ
    if env.get("WINDOWS_CERT_FILE"):
        how = ["/f", env["WINDOWS_CERT_FILE"], "/p", env.get("WINDOWS_CERT_PASSWORD", "")]
        stamp = "http://timestamp.digicert.com"
    elif env.get("TRUSTED_SIGNING_DLIB") and env.get("TRUSTED_SIGNING_METADATA"):
        how = ["/dlib", env["TRUSTED_SIGNING_DLIB"], "/dmdf", env["TRUSTED_SIGNING_METADATA"]]
        stamp = "http://timestamp.acs.microsoft.com"
    else:
        return None
    return ["sign", "/fd", "sha256", "/tr", stamp, "/td", "sha256", "/d", "O3in",
            "/du", "https://github.com/saeedjamalhussains/O3in", *how]


def signtool() -> str:
    found = shutil.which("signtool") or next(iter(sorted(
        Path("C:/Program Files (x86)/Windows Kits/10/bin").glob("10.*/x64/signtool.exe"), reverse=True)), None)
    if not found:
        raise SystemExit("A signing certificate is configured but signtool.exe wasn't found (Windows SDK).")
    return str(found)


def sign_windows(files: list[Path], args: list[str]) -> None:
    print(f"+ signtool sign ... {' '.join(f.name for f in files)}")  # args hold the certificate password
    subprocess.run([signtool(), *args, *map(str, files)], check=True)
    subprocess.run([signtool(), "verify", "/pa", *map(str, files)], check=True)


def package_windows() -> list[Path]:
    folder = DIST / "O3in"
    sign = windows_sign_args()
    if sign:
        sign_windows([folder / "O3in.exe"], sign)
    else:
        print("Not code-signed: Windows SmartScreen will ask people to confirm the first run (see docs/BUILDING.md).")
    portable = RELEASE / "O3in-Windows-Portable.zip"
    with zipfile.ZipFile(portable, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for p in folder.rglob("*"):
            z.write(p, Path("O3in") / p.relative_to(folder))
    outs = [portable]
    iscc = shutil.which("iscc") or next((str(p) for p in Path("C:/Program Files (x86)").glob("Inno Setup*/ISCC.exe")), None)
    if iscc:
        defines = [f"/DAppVersion={__version__}", f"/DSourceDir={folder}", f"/DOutputDir={RELEASE}",
                   "/DOutputName=O3in-Windows-Setup"]
        if sign:  # Inno Setup signs both the installer and the uninstaller it writes
            cmd = subprocess.list2cmdline([signtool(), *sign]).replace('"', "$q") + " $f"
            defines += ["/DSignTool=o3insign", f"/So3insign={cmd}"]
        print(f"+ {iscc} {' '.join(defines[:4])} ...")
        subprocess.run([iscc, *defines, str(ROOT / "packaging" / "windows" / "o3in.iss")], check=True)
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
    for old in (DIST, BUILD):  # only the new build is kept on this computer
        shutil.rmtree(old, ignore_errors=True)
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
