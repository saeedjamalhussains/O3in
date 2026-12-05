<p align="center">
  <img src="packaging/icons/o3in-256.png" width="112" alt="O3in icon">
</p>

<h1 align="center">O3in</h1>

<p align="center">
  O3in saves videos, photos and stories from the internet.<br>
  It keeps the best quality that the website supplies. It does not change the file.<br>
  O3in is free. It does not collect your data.
</p>

<p align="center">
  YouTube · Instagram · Facebook · X · Reddit · Pinterest · Threads
</p>

## Download

Select the file for your computer:

| Computer | File |
|---|---|
| **Mac** with Apple chip (M1, M2, M3, M4) | [**O3in-macOS-AppleSilicon.dmg**](https://github.com/saeedjamalhussains/O3in/releases/latest/download/O3in-macOS-AppleSilicon.dmg) |
| **Mac** with Intel processor | [**O3in-macOS-Intel.dmg**](https://github.com/saeedjamalhussains/O3in/releases/latest/download/O3in-macOS-Intel.dmg) |
| **Windows** 10 or 11 | [**O3in-Windows-Setup.exe**](https://github.com/saeedjamalhussains/O3in/releases/latest/download/O3in-Windows-Setup.exe) |
| **Windows**, without installation | [**O3in-Windows-Portable.zip**](https://github.com/saeedjamalhussains/O3in/releases/latest/download/O3in-Windows-Portable.zip) |
| **Linux** | [**O3in-Linux-x64.tar.gz**](https://github.com/saeedjamalhussains/O3in/releases/latest/download/O3in-Linux-x64.tar.gz) |

Each file contains all the parts that O3in needs. You do not install other software.

To find the type of your Mac, open the Apple menu and select **About This Mac**:
- If you see **Chip: Apple M…**, get the Apple chip file.
- If you see **Processor: Intel**, get the Intel file.

## Install on a Mac

1. Download the file for your Mac.
2. Open the file.
3. Move **O3in** to the **Applications** folder.
4. Open **O3in** from the **Applications** folder.

The first time, the Mac can show the message *"Apple could not verify O3in"*. This occurs because O3in is not registered with Apple. Do these steps one time:

1. Click **Done**.
2. Open **System Settings**.
3. Select **Privacy & Security**.
4. Find the message *"O3in was blocked"*.
5. Click **Open Anyway**.
6. Type your Mac password.

## Install on Windows

**With the installer:**

1. Download **O3in-Windows-Setup.exe**.
2. Open the file.
3. Follow the instructions on the screen.
4. Open **O3in** from the **Start** menu.

**Without installation:**

1. Download **O3in-Windows-Portable.zip**.
2. Right-click the file and select **Properties**.
3. Select **Unblock**, then click **OK**.
4. Extract the file.
5. Open **O3in.exe** in the **O3in** folder.

The first time, Windows can show the message *"Windows protected your PC"*. This occurs because O3in is not registered with Microsoft. Click **More info**, then click **Run anyway**.

## Install on Linux

1. Download **O3in-Linux-x64.tar.gz**.
2. Extract the file.
3. Open a terminal in the **o3in** folder.
4. Type `./install.sh` and push **Enter**.
5. Open **O3in** from the app menu.

The O3in window uses a system part with the name WebKitGTK. If this part is not on your computer, O3in opens in your web browser. To add this part, type the command for your system:

| System | Command |
|---|---|
| Ubuntu, Debian, Mint | `sudo apt install gir1.2-webkit2-4.1` |
| Fedora | `sudo dnf install webkit2gtk4.1` |
| Arch, Manjaro | `sudo pacman -S webkit2gtk-4.1` |

## Update or remove O3in

| Computer | Update | Remove |
|---|---|---|
| **Mac** | Download and install the new version. | Move **O3in** from **Applications** to the **Trash** (or **Bin**). |
| **Windows** | Download and open the new installer. | Open **Settings**, select **Apps**, find **O3in** and select **Uninstall**. |
| **Linux** | Do the installation again. | Type `~/.local/share/o3in/install.sh --uninstall` |

## Licence

O3in is free software under the [GNU General Public License v3.0 or later](LICENSE).

O3in uses this software from other people. Each part keeps its own licence:

| Software | What it does in O3in | Licence |
|---|---|---|
| [yt-dlp](https://github.com/yt-dlp/yt-dlp) | Gets videos from websites | Unlicense |
| [yt-dlp-ejs](https://github.com/yt-dlp/ejs) | Solves YouTube's JavaScript checks | Unlicense, MIT, ISC |
| [Deno](https://deno.com) | Runs that JavaScript on your computer | MIT |
| [gallery-dl](https://github.com/mikf/gallery-dl) | Gets photos, stories and posts | GPL-2.0 |
| [FFmpeg](https://ffmpeg.org) | Joins video and sound without change | GPL |
| [Python](https://www.python.org) | Runs O3in | PSF License |
| [pywebview](https://pywebview.flowrl.com) | Shows the O3in window | BSD-3-Clause |
| [Bottle](https://bottlepy.org), [proxy_tools](https://github.com/jtushman/proxy_tools) | Help the O3in window | MIT |
| [Requests](https://requests.readthedocs.io), [urllib3](https://urllib3.readthedocs.io), [charset-normalizer](https://github.com/jawah/charset_normalizer) | Connect to websites | Apache-2.0, MIT, MIT |
| [idna](https://github.com/kjd/idna) | Reads website names | BSD-3-Clause |
| [certifi](https://github.com/certifi/python-certifi) | Checks secure connections | MPL-2.0 |
| [typing_extensions](https://github.com/python/typing_extensions) | Helps Python | PSF License |
| [PyObjC](https://github.com/ronaldoussoren/pyobjc) (Mac) | Connects O3in to the Mac | MIT |
| [pythonnet](https://github.com/pythonnet/pythonnet), [clr-loader](https://github.com/pythonnet/clr-loader) (Windows) | Connect O3in to Windows | MIT |
| [Microsoft Edge WebView2](https://developer.microsoft.com/microsoft-edge/webview2/) (Windows) | Shows web pages in the window | Microsoft WebView2 SDK licence |
| [PyGObject](https://pygobject.gnome.org), [pycairo](https://github.com/pygobject/pycairo) (Linux) | Connect O3in to Linux | LGPL-2.1 |
| [PyInstaller](https://pyinstaller.org) | Starts the app | GPL-2.0 with exception |
