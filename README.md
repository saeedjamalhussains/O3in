<p align="center">
  <img src="packaging/icons/o3in-256.png" width="112" alt="O3in icon">
</p>

<h1 align="center">O3in</h1>

<p align="center">
  Save videos, photos and stories from the internet, in the best quality the website offers.<br>
  O3in never re-encodes your files. It is free, and it does not collect your data.
</p>

<p align="center">
  <b>Version 1.6</b> · Mac · Windows · Linux · Android<br>
  YouTube · Instagram · Facebook · X · Reddit · Pinterest
</p>

## Download

| Computer | File |
|---|---|
| **Mac** with Apple chip (M1, M2, M3, M4) | [**O3in-macOS-AppleSilicon.dmg**](https://github.com/saeedjamalhussains/O3in/releases/latest/download/O3in-macOS-AppleSilicon.dmg) |
| **Mac** with Intel processor | [**O3in-macOS-Intel.dmg**](https://github.com/saeedjamalhussains/O3in/releases/latest/download/O3in-macOS-Intel.dmg) |
| **Windows** 10 or 11 | [**O3in-Windows-Setup.exe**](https://github.com/saeedjamalhussains/O3in/releases/latest/download/O3in-Windows-Setup.exe) |
| **Windows**, without installation | [**O3in-Windows-Portable.zip**](https://github.com/saeedjamalhussains/O3in/releases/latest/download/O3in-Windows-Portable.zip) |
| **Linux** | [**O3in-Linux-x64.tar.gz**](https://github.com/saeedjamalhussains/O3in/releases/latest/download/O3in-Linux-x64.tar.gz) |
| **Android** 10 or later | [**O3in-Android.apk**](https://github.com/saeedjamalhussains/O3in/releases/latest/download/O3in-Android.apk) |

Everything O3in needs is inside the file. You don't install anything else.

Not sure which Mac you have? Open the Apple menu and choose **About This Mac**. **Chip: Apple M…** means Apple chip. **Processor: Intel** means Intel.

## What O3in does

- **Best quality by default.** O3in picks the best version the website has, and joins video and sound without re-encoding.
- **Choose exactly what you want.** Best quality, a chosen resolution, a small file, video only, audio only, or the complete post with its caption.
- **Pick items.** From a carousel, gallery or playlist, save only the items you choose.
- **Auto framing.** Make vertical (9:16), portrait (4:5), square (1:1) or wide (16:9) copies that follow the person or the action.
- **Many links at once.** Paste several links and they download together in the queue. Nothing is kept once they're saved.
- **Your folder.** Save to any folder you like, and optionally sort into folders by site and account.
- **Your sign-in, safely.** For stories, private accounts you follow and age-restricted videos, sign in through your browser. O3in never asks for or stores your password.
- **Updates itself.** When a new version is out, click **Update**.
- **Looks at home.** O3in follows the look of your Mac, Windows or Linux.

## What's new in 1.6

Auto framing (Mac, Windows, Linux) now understands the scene, like a camera operator would.

- **Finds far more faces.** A small neural face finder (YuNet) replaces the old one, so faces turned to the side, small, half-lit or partly hidden are found too: in our test videos, faces were found in 63–100% of moments instead of 1–29%. It is also quicker.
- **Follows people when their face can't be seen.** Turned away, hidden by a hand, far away or in the dark, the person is still followed (NanoDet, a small neural finder for people and things). With nobody in the picture, it follows what moves on its own: cars, animals, balls and the like, never furniture.
- **Follows whoever is talking, singing or moving.** Not one fixed face for a whole shot: when several people are in the picture, the frame goes to the one who is active, keeps others beside them when they fit, and never flicks back and forth. When it changes to someone across the picture, it cuts to them instead of sweeping past everything in between.
- **No faces cut in half.** A face at the edge of the frame is either brought in whole or left out.
- **Zooms with the scene.** Closer on one person, wider for a group, slowly and only for a clear change. Held shots of a person get a slight push in, like a camera creeping closer.
- **Thinks ahead.** Each face and person is followed from moment to moment where they are heading, allowing for the original camera's own panning, and a moving subject gets room in front of them, so the frame is never chasing them.
- A video sent to the Frame page from a browser no longer leaves its temporary copy behind for a moment after it is done.
- The face and person finders are small (under 4 MB together), work offline and are free to use (MIT and Apache-2.0 licences).

## What's new in 1.5

- **A new look.** The desktop app has a sidebar with four places: **Download**, **Frame**, **Queue** and **Sign-ins**. Choices are grouped lists, each with one clear button, and extra options stay out of the way until you open them. Each system keeps its own fonts, colours and accent, in light and dark. In a narrow window the sidebar becomes a bar along the top.
- **Auto framing for Reels, Shorts and TikTok** (Mac, Windows, Linux), on its own **Frame** page with its own settings. Paste a link, or choose a video on your computer, pick **9:16**, **4:5**, **1:1** or **16:9**, and O3in saves a copy in each shape. It finds the faces, or the movement, and keeps them in the picture, and starts fresh at every cut. Black bars are left out.
- **Calm, smooth camera moves.** The frame holds still while the subject stays near the middle. When the subject really moves, the frame makes one slow move after it, easing in and out, then rests. Brief flickers in where the subject seems to be never move it. Each shot keeps one zoom, and the frame moves by single pixels, so slow pans don't judder. Wide shots of people get a gentle zoom, never so far that the picture turns soft.
- **Whole picture, blurred sides.** Instead of cropping, a version can show the whole video over a blurred copy of itself.
- **Sound clean-up.** Even out the loudness to what social apps use (-14 LUFS), and optionally take out background noise such as hum, fans and hiss. The sound stays in sync.
- **Auto captions** (Apple Silicon Macs, Windows, Linux). What is said is written on the video a few words at a time, with the spoken word lit up. Each shape gets captions sized for it, never more than two lines: on tall videos they sit above the apps' buttons, and on feed posts and wide videos they sit lower. Speech is recognised on your computer with whisper.cpp; its speech model (190 MB) is downloaded the first time. The captions are part of the picture, so there is no extra file to keep with the video. They work with any ffmpeg: where ffmpeg can't draw text itself (Homebrew's has no libass), O3in draws them with Pillow.
- **Captions in your language.** Choose the language spoken (Hindi, Telugu, Tamil, Kannada, Malayalam, Marathi, Bengali, Gujarati, Punjabi, Urdu, Spanish, Arabic, Japanese… 30 by name, or let O3in recognise it) and how it is written: in the language's own letters, in English letters the way people type in chats (Hinglish "kya haal hai", Tinglish "chala bagundi"), or translated into English. English words in the speech stay in English. Languages other than English use whisper's larger turbo model (574 MB, downloaded the first time). Hindi is recognised very well; Telugu, Tamil and some other languages less so, a limit of whisper itself. Drawing Indian and Arabic letters needs ffmpeg with libass (O3in's own ffmpeg has it); with another ffmpeg, Indian languages are written in English letters instead. On the command line: `--caption-language hi --caption-letters roman`.
- The framed copies are new files, so they are re-encoded (H.264 MP4, sound copied when it can be). From a link, the Frame page saves only the framed copies; the video it downloads to make them is deleted afterwards (`o3in get --frame 9:16 --only-framed` on the command line). You can also drop or choose your own video on the Frame page, with captions and quality up to 4K: in the O3in window the copies go next to it; when it is sent from a browser, it is framed in a private temporary folder and only the copies are saved, in your download folder.
- **Audio fixes.** "Audio only" from sites that only offer combined files (X, some Facebook videos) is now saved as an .m4a file that QuickTime, Music and phones play, instead of .mka. When a site offers a post without any sound, O3in says so, instead of saving a silent file without a word or failing with a technical error. Videos whose picture and sound O3in couldn't join into one WebM or MKV file (a false alarm in its own check) are joined again: before, picture and sound were saved as separate files, so the video and its framed copies had no sound. ffmpeg can now open https links on macOS ("certificate verify failed" before), which stream downloads and reading video details depend on.

## What's new in 1.3.2

- **Videos keep their sound on Android.** Facebook now sends most videos in a form the phone can't join with the sound, so O3in takes Facebook's finished MP4, which has it. On every site, if joining ever fails, O3in saves the version that already has sound instead of a silent video.
- Facebook videos that come only as a finished file are recognised on every system.
- **Threads is no longer supported.** Threads no longer shows its videos to download tools, so O3in removed it, including its sign-in.

## What's new in 1.3

- **O3in for Android.** Paste a link or share it to O3in, choose the quality, and get one MP4. Downloads keep going in the background.
- **Sign-ins on Android.** Sign in on the site's own page inside O3in for stories, private accounts you follow and age-restricted videos.

## What's new in 1.2.1

- Videos are saved on their own, without a separate cover image (.webp) beside them. **Complete post** still saves it.

## What's new in 1.2

- Wide films are named by their real quality: a 3840×1608 film shows as **4K**, not "1608p".
- The progress bar moves smoothly forward over the whole download, instead of starting again for the video, the sound and each item.
- No download history: saved downloads leave the queue a few seconds after they finish.

## What's new in 1.1

- Click **Update** inside O3in to get new versions on every system.
- Choose which items of a carousel, gallery or playlist to save.
- Save to any folder. O3in no longer keeps a record file next to your downloads.
- A cleaner window that follows your system's look, with **Show in Finder** (or Explorer) for finished downloads.
- A clearer **All formats** list and a caption you can expand and copy.
- Keyboard shortcuts: **⌘1–3** (Ctrl on Windows and Linux) to switch tabs, **⌘L** for the link box, **⌘↩** to download.
- Fixes for videos with non-English titles on Windows.

## Install

### Mac

1. Open the downloaded file.
2. Drag **O3in** into **Applications**.
3. Open **O3in** from **Applications**.

The first time, the Mac may say *"Apple could not verify O3in"*, because O3in isn't registered with Apple. Do this once:

1. Click **Done**.
2. Open **System Settings → Privacy & Security**.
3. Find *"O3in was blocked"* and click **Open Anyway**.

### Windows

**Installer:** open **O3in-Windows-Setup.exe**, follow the steps, then open **O3in** from the **Start** menu.

**Without installing:** right-click **O3in-Windows-Portable.zip**, choose **Properties**, tick **Unblock**, click **OK**. Extract it into a folder of your own (for example Documents), then open **O3in.exe**.

The first time, Windows may say *"Windows protected your PC"*, because O3in isn't registered with Microsoft. Click **More info**, then **Run anyway**.

### Linux

1. Extract **O3in-Linux-x64.tar.gz**.
2. Open a terminal in the **o3in** folder and run `./install.sh`.
3. Open **O3in** from your app menu.

O3in's window needs WebKitGTK. Without it, O3in opens in your web browser instead. To add it:

| System | Command |
|---|---|
| Ubuntu, Debian, Mint | `sudo apt install gir1.2-webkit2-4.1` |
| Fedora | `sudo dnf install webkit2gtk4.1` |
| Arch, Manjaro | `sudo pacman -S webkit2gtk-4.1` |

### Android

1. On your phone, download **O3in-Android.apk**.
2. Open it. If Android asks, allow your browser to install apps, then tap **Install**.
3. Open **O3in**.

To save a post, tap **Share** in Instagram, YouTube, X or any app, and choose **O3in**. Or paste the link.

On Android, O3in keeps it simple:
- Every video is saved as one **MP4**. You only choose the quality (**Best**, 1080p, 720p…).
- Files go to **Downloads/O3in**. Tap **Change** to pick another folder.
- Downloads keep going in the background, with progress in a notification.
- Nothing is remembered: no history and no account.

**Sign-ins on Android.** For stories, private accounts you follow and age-restricted videos, tap **Sign-ins**, choose the site and sign in on its own page inside O3in. You type your password into the site, never into O3in. Each sign-in is used only for its own site and stays on your phone. **Sign out** deletes it. Android doesn't let apps read your browser's sign-ins, so you sign in once inside O3in. Google may refuse sign-ins inside apps, so YouTube sign-in may not work.

## Update or remove

O3in checks for new versions by itself. When one is ready, click **Update**, then **Restart now**. If O3in can't update itself (for example, a Mac app opened outside **Applications**), it tells you why and offers the download.

| Computer | Remove |
|---|---|
| **Mac** | Move **O3in** from **Applications** to the **Bin**. |
| **Windows** | **Settings → Apps**, find **O3in**, choose **Uninstall**. For the portable copy, delete its folder. |
| **Linux** | Run `~/.local/share/o3in/install.sh --uninstall` |
| **Android** | Touch and hold **O3in**, then choose **Uninstall**. |

## More

- [Build O3in, command line and releases](docs/BUILDING.md)
- [Licence](docs/LICENSE): GPL-3.0-or-later, and the [licences of the software O3in uses](docs/LICENCES.md)
