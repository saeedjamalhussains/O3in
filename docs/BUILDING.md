# Building O3in

This page is for people who want to build O3in or change it. To use O3in, download it from the [README](../README.md).

## Run from source

You need Python 3.10 or newer, and ffmpeg on your computer.

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[app,dev]"
.venv/bin/o3in app            # open the O3in window
.venv/bin/o3in serve          # or open it in your web browser
.venv/bin/python -m pytest -q # run the tests
```

## Command line

The same features are available from a terminal:

```bash
o3in analyse <link>                  # show every format the website offers
o3in get <link> [<link> ...]         # download one or more links
o3in get <link> --items 1,3,5-7      # only these items of a carousel, gallery or playlist
o3in get <link> -m audio_only -o ~/Music  # choose the mode and the folder
o3in get <link> --frame 9:16,1:1     # also make auto-framed copies (9:16, 4:5, 1:1, 16:9)
o3in frame video.mp4 --to 9:16,4:5   # auto-frame a video file on this computer
o3in frame video.mp4 --fit blur --sound clean --captions   # whole picture, cleaner sound, captions
o3in signin instagram                # use your browser's Instagram sign-in
o3in config                          # show or change settings
o3in doctor                          # check that ffmpeg, Deno and the rest work
```

Type `o3in <command> --help` for every option.

## Build the apps

Each system builds its own app. Run these on the system you build for:

```bash
python3 -m venv .venv-build
.venv-build/bin/pip install -e ".[build]"
.venv-build/bin/python scripts/fetch_ffmpeg.py   # bundle ffmpeg, ffprobe and Deno (checksums are checked)
.venv-build/bin/python scripts/build_app.py      # the result is in dist/release/
```

`build_app.py` deletes the old `dist/` and `build/` folders first, so only the new build stays.

| System | Result |
|---|---|
| Mac | `O3in-macOS-AppleSilicon.dmg` or `O3in-macOS-Intel.dmg` |
| Windows | `O3in-Windows-Setup.exe` (needs [Inno Setup](https://jrsoftware.org/isinfo.php)) and `O3in-Windows-Portable.zip` |
| Linux | `O3in-Linux-x64.tar.gz` |
| Android | `O3in-Android.apk` (see below) |

The file names have no version number, so the README's download links always point to the newest release.

## The Android app

The Android app (`android/`) is a small Kotlin app whose screens are built with Jetpack Compose and
Material 3 (`android/app/src/main/java/org/o3in/android/ui/`). It runs O3in's Python engine inside the app with [Chaquopy](https://chaquo.com/chaquopy/),
and joins video and sound with Android's own MediaMuxer instead of ffmpeg, so every video is one MP4.
`o3in/android.py` is the bridge between the two.

Sign-ins on Android happen on each site's own page in a web view (`LoginActivity`). When the person
taps **Done**, the app reads only that site's cookies from the web view's private storage and hands
them to the engine (`android.set_signin`). They are held in memory, plus a private cookies file for
gallery-dl that is deleted on sign-out. Android doesn't let apps read another app's browser cookies.

You need JDK 17, the Android SDK (API 35) and Python 3.12. Gradle comes with the project:

```bash
cd android && ./gradlew assembleRelease   # the result is app/build/outputs/apk/release/app-release.apk
```

Run the app's own tests (navigation and wording) with `./gradlew testDebugUnitTest`.

Set `CHAQUOPY_BUILD_PYTHON` to your Python 3.12 if it isn't the first `python3.12` on your PATH.
The APK holds only the 64-bit ARM (arm64) build, which nearly every phone uses.

## Releases

GitHub Actions ([`build.yml`](../.github/workflows/build.yml)) tests and builds all the apps on every push. To publish a release, set the version in `o3in/__init__.py` and `pyproject.toml`, push, then push a tag:

```bash
git tag -a v1.5.0 -m "O3in 1.5.0"
git push origin v1.5.0
```

The tag's build publishes the apps as the latest release. Apps that people already have find it within an hour and offer **Update**.

Only the newest builds are kept. Each release deletes the older releases (their git tags stay), and each build deletes the build files of earlier runs.

## Signing (optional)

Without signing, the apps work, but people confirm them once the first time (see the README). To remove that step, add these secrets in GitHub under **Settings → Secrets and variables → Actions**.

<details>
<summary><b>Mac: sign and notarize</b></summary>

This needs an [Apple Developer Program](https://developer.apple.com/programs/) membership.

| Secret | What it is |
|---|---|
| `MACOS_CERTIFICATE` | Your **Developer ID Application** certificate, exported from Keychain Access as `.p12`, then `base64 -i cert.p12 \| pbcopy` |
| `MACOS_CERTIFICATE_PASSWORD` | The password you set when you exported the `.p12` |
| `APPLE_ID` | Your Apple Account email |
| `APPLE_TEAM_ID` | The 10-character Team ID from developer.apple.com → Membership |
| `APPLE_APP_PASSWORD` | An app-specific password from account.apple.com → Sign-In and Security |

Without them, the Mac app is signed ad-hoc.

</details>

<details>
<summary><b>Windows: code signing</b></summary>

Use a `.pfx` certificate:

| Secret | What it is |
|---|---|
| `WINDOWS_CERTIFICATE` | The `.pfx` file as base64 |
| `WINDOWS_CERTIFICATE_PASSWORD` | Its password |

Or use [Azure Trusted Signing](https://learn.microsoft.com/azure/trusted-signing/):

| Secret | What it is |
|---|---|
| `TRUSTED_SIGNING_ENDPOINT`, `TRUSTED_SIGNING_ACCOUNT`, `TRUSTED_SIGNING_PROFILE` | Your Trusted Signing endpoint, account and certificate profile |
| `AZURE_TENANT_ID`, `AZURE_CLIENT_ID`, `AZURE_CLIENT_SECRET` | An Azure app that may sign with that account |

Without them, the Windows app is not signed.

</details>

<details>
<summary><b>Android: a release key</b></summary>

Android only installs a new version over an old one when both are signed with the same key. Make a key once and keep it safe:

```bash
keytool -genkeypair -v -keystore o3in-release.jks -alias o3in -keyalg RSA -keysize 4096 -validity 10000
base64 -i o3in-release.jks | pbcopy
```

| Secret | What it is |
|---|---|
| `ANDROID_KEYSTORE` | The `.jks` file as base64 |
| `ANDROID_KEYSTORE_PASSWORD` | The keystore password |
| `ANDROID_KEY_ALIAS` | The key's alias (`o3in` above) |
| `ANDROID_KEY_PASSWORD` | The key's password, if it differs from the keystore's |

Without them, the APK is signed with a throwaway debug key, and each new version must be installed after removing the old one.

</details>

<details>
<summary><b>Signed checksums</b></summary>

Every release has `SHA256SUMS.txt`. With these secrets it is also signed with GPG:

| Secret | What it is |
|---|---|
| `GPG_PRIVATE_KEY` | An ASCII-armoured private key |
| `GPG_PASSPHRASE` | Its passphrase |

</details>

## Project layout

```
o3in/
  app.py         the desktop window around the interface
  web/           the local interface (server and single-page UI)
  cli.py         the command line
  engine.py      analyse → choose → download → verify
  quality.py     formats, modes, best-quality choice, containers
  adapters/      yt-dlp and gallery-dl, chosen per website
  merge.py       joins video and sound with ffmpeg (no re-encoding), checks files with ffprobe
  reframe.py     auto framing: finds and follows faces (YuNet), people (NanoDet) and movement, glides and zooms, crops to 9:16, 4:5, 1:1
                 or 16:9 (or fits the whole picture over blurred sides); evens out the sound
  captions.py    auto captions: whisper.cpp speech to text, short phrases lit word by word
  signin.py      per-site sign-in from your browser, read on your computer only
  update.py      in-app updates from GitHub releases
  android.py     the bridge the Android app calls
  queue.py       the download queue, with retries
  runtime.py     finds the bundled tools inside the app
android/         the Android app (Kotlin, Jetpack Compose + Material 3, Chaquopy)
packaging/       the app recipe, icons, Windows installer, Linux installer
scripts/         build_app.py, fetch_ffmpeg.py, make_icons.py
tests/           the tests (pytest)
docs/            this page, the licence and the third-party licences
```

To add a website, add it to `ROUTES` in `o3in/adapters/__init__.py`.
