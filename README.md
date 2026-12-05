<p align="center">
  <img src="packaging/icons/o3in-256.png" width="112" alt="O3in icon">
</p>

<h1 align="center">O3in</h1>

<p align="center">
  Save videos, photos and stories in the best quality the platform actually serves, with nothing re-encoded.<br>
  Free, open source and private. Works on macOS, Windows and Linux.
</p>

<p align="center">
  YouTube · Instagram · Facebook · X · Reddit · Pinterest · Threads
</p>

## Download

| System | Download | Then |
|---|---|---|
| **macOS** (M1/M2/M3/M4 Apple Silicon) | [**O3in-macOS-AppleSilicon.dmg**](https://github.com/saeedjamalhussains/O3in/releases/latest/download/O3in-macOS-AppleSilicon.dmg) | Open it, drag **O3in** to **Applications** |
| **macOS** (Intel) | [**O3in-macOS-Intel.dmg**](https://github.com/saeedjamalhussains/O3in/releases/latest/download/O3in-macOS-Intel.dmg) | Open it, drag **O3in** to **Applications** |
| **Windows** 10 / 11 | [**O3in-Windows-Setup.exe**](https://github.com/saeedjamalhussains/O3in/releases/latest/download/O3in-Windows-Setup.exe) | Run it (no admin rights needed) |
| **Windows** (no install) | [**O3in-Windows-Portable.zip**](https://github.com/saeedjamalhussains/O3in/releases/latest/download/O3in-Windows-Portable.zip) | Unzip, run `O3in.exe` |
| **Linux** x64 | [**O3in-Linux-x64.tar.gz**](https://github.com/saeedjamalhussains/O3in/releases/latest/download/O3in-Linux-x64.tar.gz) | Extract, run `./install.sh` |

Everything is included: ffmpeg, yt-dlp and gallery-dl ship inside the app. [All versions →](https://github.com/saeedjamalhussains/O3in/releases)

<details>
<summary><b>First launch</b></summary>

- **macOS:** O3in isn't notarized by Apple yet, so the first time macOS says it *"could not verify O3in is free of malware"*. Approve it once:
  1. Click **Done** (not *Move to Bin*).
  2. Open **System Settings → Privacy & Security**, scroll down to *"O3in was blocked…"* and click **Open Anyway**, then **Open Anyway** again and enter your Mac password.

  Or, in Terminal, after moving O3in to Applications:
  ```bash
  xattr -dr com.apple.quarantine /Applications/O3in.app
  ```
  Either way, it's only needed once; after that O3in opens normally.
- **Windows:** if SmartScreen warns about an unknown publisher, choose **More info** → **Run anyway**. The window uses Edge WebView2, which is built into Windows 10/11.
- **Linux:** the window needs WebKitGTK (`sudo apt install gir1.2-webkit2-4.1`). Without it, O3in opens in your browser instead.

</details>

## Using it

1. Paste a link. O3in checks it and shows what that post really offers: resolution, frame rate, HDR, codecs and size.
2. Choose what to save:

   | Mode | What you get |
   |---|---|
   | **Best quality** | The highest quality available (the default) |
   | **Choose quality** | Pick resolution, frame rate, HDR or codec yourself |
   | **Balanced** | Best up to 1080p |
   | **Data saver** | The smallest version, 360p or above |
   | **Video only** / **Audio only** | Just one stream, copied out unchanged |
   | **Complete post** | Media, captions, subtitles, thumbnail and metadata |

3. Download. Paste several links at once to queue them.

Files are saved to `Downloads/O3in/<platform>/<account>/`.

### Stories and private posts

Stories, highlights, posts from private accounts you follow, and age-restricted videos need you to be logged in. O3in never asks for your password:

1. Log in to the site in your usual browser.
2. In O3in's **Sign-ins** tab, turn sign-in on for that site. It uses your default browser unless you pick another.

O3in reads only that site's sign-in, only on your computer, and sends it only to that site. Some systems need permission first, and O3in tells you when:

- **macOS:** give O3in **Full Disk Access** (System Settings → Privacy & Security).
- **Windows:** Chrome and Edge lock their sign-ins, so use **Firefox** for sign-in.

If a sign-in can't be used, public posts still open without it.

## What O3in promises

- **No hidden downgrades.** It shows only the formats the source really has. If the quality you asked for isn't there, it tells you instead of quietly giving you less.
- **No re-encoding.** Separate video and audio are joined with `ffmpeg -c copy`, then checked stream by stream with ffprobe. If anything differs, the original streams are kept.
- **The right container.** It picks MP4, WebM or MKV to match the codecs, and won't put streams in a container that can't hold them.
- **Private by design.** No account, analytics, telemetry or download history. The interface runs only on your computer, on a random local port with a new secret key every launch, and the window keeps no cookies or cache.
- **Within the rules.** No DRM removal, no paywall bypass, no access to private accounts you can't already see. It's for media you own, that's openly licensed, or that you're allowed to save. "Best quality" means the best the platform distributes, which may not be the creator's original file.

## Command line

The app works from a terminal too (`O3in` on Windows, `/Applications/O3in.app/Contents/MacOS/O3in` on macOS, `o3in` on Linux), or install from source:

```bash
python3 -m venv .venv && .venv/bin/pip install -e .     # needs ffmpeg installed separately
```

```bash
o3in analyse <url>                       # list every format the source offers
o3in get <url> [<url> ...]               # best quality
o3in get -m data_saver <url>             # or: custom, balanced, video_only, audio_only, complete_post
o3in get -m custom --height 2160 --hdr HDR10 <url>
o3in get -b links.txt -j 4               # a file of links, 4 at a time
o3in signin instagram                    # use your Instagram sign-in from your default browser
o3in app                                 # the window   (pip install -e ".[app]")
o3in serve                               # the same interface in your browser
o3in doctor                              # check the setup
```

## Building the apps

Each system builds its own app:

```bash
python3 -m venv .venv-build && .venv-build/bin/pip install -e ".[build]"
.venv-build/bin/python scripts/fetch_ffmpeg.py    # bundle ffmpeg (checksum-verified)
.venv-build/bin/python scripts/build_app.py        # → dist/release/
```

GitHub Actions ([`build.yml`](.github/workflows/build.yml)) builds and tests all of them on every push. Pushing a version tag publishes them as the latest release, which the download links above point to:

```bash
git tag v0.1.0 && git push origin v0.1.0
```

<details>
<summary><b>Signing the Mac app so it opens with no warning</b></summary>

This needs an [Apple Developer Program](https://developer.apple.com/programs/) membership. Add these repository secrets (**Settings → Secrets and variables → Actions**) and every release is signed and notarized automatically:

| Secret | What it is |
|---|---|
| `MACOS_CERTIFICATE` | Your **Developer ID Application** certificate exported from Keychain Access as `.p12`, then `base64 -i cert.p12 \| pbcopy` |
| `MACOS_CERTIFICATE_PASSWORD` | The password you set when exporting the `.p12` |
| `APPLE_ID` | Your Apple Account email |
| `APPLE_TEAM_ID` | The 10-character Team ID from developer.apple.com → Membership |
| `APPLE_APP_PASSWORD` | An app-specific password from account.apple.com → Sign-In and Security |

Without them, the Mac app is signed ad-hoc and people approve it once, as described under *First launch*.

</details>

<details>
<summary><b>Project layout</b></summary>

```
o3in/
  app.py         desktop window around the interface
  web/           local interface (server + single-page UI)
  cli.py         command line
  engine.py      analyse → choose → download → verify → archive
  quality.py     formats, modes, zero-downgrade selection, containers
  adapters/      yt-dlp and gallery-dl, routed per platform
  merge.py       lossless ffmpeg merge, audio extraction, ffprobe checks
  signin.py      per-site browser sign-in, read locally
  queue.py       download queue with retries
  runtime.py     finding the bundled tools inside the app
packaging/       app recipe, icons, Windows installer, Linux launcher
scripts/         build_app.py, fetch_ffmpeg.py, make_icons.py
tests/           test suite (pytest)
```

To add a platform, add it to `ROUTES` in `o3in/adapters/__init__.py`.

</details>

## Licence

[GPL-3.0-or-later](https://www.gnu.org/licenses/gpl-3.0.html). It builds on [yt-dlp](https://github.com/yt-dlp/yt-dlp), [gallery-dl](https://github.com/mikf/gallery-dl), [FFmpeg](https://ffmpeg.org) and [pywebview](https://pywebview.flowrl.com).
