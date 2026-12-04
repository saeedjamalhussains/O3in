# O3in

A free, open-source, privacy-first media downloader and archiver for YouTube, Instagram, Facebook, X, Reddit, Pinterest and Threads, with a strict zero-downgrade policy.

O3in runs as a desktop app on macOS, Windows and Linux, and as a command-line tool.

## Desktop app

Download the build for your system from the project's Releases page:

| System | File | Install |
|---|---|---|
| macOS (Apple Silicon or Intel) | `O3in-<version>-macos-<arch>.dmg` | Open it and drag **O3in** to Applications. |
| Windows 10/11 | `O3in-<version>-windows-x64-setup.exe` | Run it (no admin rights needed). A portable `.zip` is also available. |
| Linux x64 | `O3in-<version>-linux-x64.tar.gz` | Extract and run `./install.sh`, or run `./o3in` directly. |

The app opens in its own window. ffmpeg, yt-dlp and gallery-dl are included, so there's nothing else to install. The window keeps no cookies, cache or history between runs. O3in's interface is served only to the window, on a random port on `127.0.0.1`, with a new secret key each launch.

- **macOS:** the builds aren't notarized yet, so the first time, right-click O3in → **Open** → **Open**. To use a browser sign-in, give O3in **Full Disk Access** (System Settings → Privacy & Security). O3in tells you when it needs this.
- **Windows:** uses the Edge WebView2 runtime built into Windows 10/11. SmartScreen may warn about an unknown publisher; choose **More info → Run anyway**.
- **Linux:** the window needs WebKitGTK (`sudo apt install gir1.2-webkit2-4.1`). Without it, O3in opens in your browser instead.

The app also works from a terminal: `O3in get <url>` on Windows, `/Applications/O3in.app/Contents/MacOS/O3in get <url>` on macOS, `o3in get <url>` on Linux.

### Building it yourself

```bash
python3 -m venv .venv-build && .venv-build/bin/pip install -e ".[build]"
.venv-build/bin/python scripts/fetch_ffmpeg.py   # optional: bundle ffmpeg
.venv-build/bin/python scripts/build_app.py       # result in dist/release/
```

Build on each system for that system. `.github/workflows/build.yml` builds all four (macOS arm64 and x64, Windows, Linux) on every push. Pushing a `v*` tag publishes them to a draft release. To run the window straight from source: `pip install -e ".[app]"`, then `o3in app`.

## Command line (from source)

```bash
python3 -m venv .venv && .venv/bin/pip install -e .
```

Install **FFmpeg** (which includes ffprobe) to merge separate video and audio streams losslessly. Without it, O3in keeps the streams as separate files instead of lowering quality.

```bash
brew install ffmpeg        # macOS
winget install ffmpeg      # Windows
sudo apt install ffmpeg    # Debian/Ubuntu
```

Check your setup with `o3in doctor`.

## Use

```bash
o3in analyse <url>                         # every format the source really offers
o3in get <url> [<url> ...]                 # best accessible quality (default)
o3in get -m custom --height 2160 --hdr HDR10 <url>
o3in get -m audio_only <url>
o3in get -m complete_post <url>            # media + subtitles + thumbnail + metadata JSON
o3in get -b links.txt -j 4
o3in serve                                 # local web UI at http://127.0.0.1:8733
o3in app                                   # the same UI in its own window
o3in config --set download_dir=~/Media concurrency=4
```

Modes: `original`, `custom`, `balanced` (≤1080p), `data_saver`, `video_only`, `audio_only`, `images_only`, `complete_post`.

## How quality is guaranteed

- Only formats the source actually serves are listed. Formats protected by DRM, and storyboards, are dropped.
- Formats are ranked by resolution (short side, so vertical videos are labelled correctly), then dynamic range (DV > HDR10+ > HDR10 > HLG > SDR), then frame rate, then bitrate.
- If the requested quality isn't available, O3in raises `QualityUnavailable` and lists what is available. It never falls back silently.
- Video and audio are merged with `ffmpeg -c copy`. The result is checked with ffprobe (codec, size, frame rate, pixel format, colour transfer and primaries, sample rate, channels). On any mismatch the merged file is deleted and the original streams are kept.
- The container is chosen to match the streams' codecs: MP4 for H.264/HEVC with AAC, WebM for VP9/AV1 with Opus, otherwise MKV. If you ask for a container that can't hold the streams, O3in refuses and lists the ones that can.

## Layout

```
o3in/
  urls.py        URL validation, platform detection, batch link extraction
  sanitize.py    safe filenames, path-escape protection, folder templates
  quality.py     format model, modes, zero-downgrade selection, containers
  adapters/      yt-dlp and gallery-dl adapters + per-platform routing
  merge.py       lossless FFmpeg merge + FFprobe verification
  engine.py      analyse → select → storage check → download → verify → archive
  queue.py       concurrent queue, retries with backoff, pause/resume/cancel
  archive.py     Complete Post metadata JSON with SHA-256 per file
  cli.py, web/   interfaces
  app.py         desktop window (pywebview) around the web UI
  runtime.py     finding bundled ffmpeg / gallery-dl in the packaged app
packaging/       PyInstaller recipe, icons, Windows installer, Linux launcher
scripts/         build_app.py, fetch_ffmpeg.py, make_icons.py
```

Adding a platform means editing `ROUTES` in `adapters/__init__.py`, and implementing `Adapter` if neither yt-dlp nor gallery-dl supports it.

## Privacy

No accounts, analytics, telemetry or download history. Only your settings and media are stored, on your device: run `o3in doctor` to see the data folder. The web UI listens on loopback only, rejects foreign `Host` and `Origin` headers and cross-site requests, and its API only answers the page it served, which holds a secret key made fresh each launch. Browser sign-in cookies are read only for the site in question and kept in memory, never on disk. By default O3in is anonymous, so it only downloads posts anyone can open without an account.

### Signing in (optional)

Stories, posts from private accounts you follow, and age-restricted videos need you to be logged in. O3in never asks for your password. Instead:

1. Log in to the site (for example Instagram) in your browser as you normally would.
2. Tell O3in which browser to use for that site, either in the web UI's **Sign-ins** tab (or the prompt that appears when a link needs it), or from the terminal:

```bash
o3in signin                       # show what's on
o3in signin instagram             # use your Instagram login from your default browser
o3in signin instagram brave       # ...or from a specific browser
o3in signin instagram off         # stop using it
```

O3in checks you're actually logged in, then reads that site's session cookies from the browser on this computer, and sends them only to that site. Other sites stay anonymous. On macOS, Chrome-based browsers ask once to use their keychain item (click **Always Allow**); Safari needs **Full Disk Access** for the app running O3in. Stories and highlights are read with gallery-dl, which handles them more reliably than yt-dlp. Signing in only shows what your own account can see; O3in doesn't bypass private accounts, paywalls or DRM.

## Scope and limits

O3in is for personally owned, openly licensed or otherwise authorised media. It does not bypass DRM, paywalls or private-account protections. It can't restore quality the platform has already removed: "original" means the best representation the platform distributes, which may not be the creator's master file.

Known MVP gaps:
- Per-download pause isn't available; pausing holds the queue, and interrupted downloads resume with `continuedl`.
- Instagram carousels that mix images and videos save only their videos through yt-dlp.
- Mobile, PWA and packaged builds aren't done yet.

## Licence

GPL-3.0-or-later (compatible with gallery-dl's GPL-2.0+ and yt-dlp's Unlicense).
# O3in
