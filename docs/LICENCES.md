# Licences

O3in is free software under the [GNU General Public License v3.0 or later](LICENSE).

O3in uses this software from other people. Each part keeps its own licence:

| Software | What it does in O3in | Licence |
|---|---|---|
| [yt-dlp](https://github.com/yt-dlp/yt-dlp) | Gets videos from websites | Unlicense |
| [yt-dlp-ejs](https://github.com/yt-dlp/ejs) | Solves YouTube's JavaScript checks | Unlicense, MIT, ISC |
| [Deno](https://deno.com) | Runs that JavaScript on your computer | MIT |
| [gallery-dl](https://github.com/mikf/gallery-dl) | Gets photos, stories and posts | GPL-2.0 |
| [FFmpeg](https://ffmpeg.org) | Joins video and sound without change; makes the framed versions (x264) | GPL |
| [NumPy](https://numpy.org) | Measures the pictures for auto framing | BSD-3-Clause |
| [OpenCV](https://opencv.org) | Runs the face finder for auto framing | Apache-2.0 |
| [YuNet](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet) (face_detection_yunet_2023mar.onnx, in `o3in/models`) | The face finder for auto framing | MIT |
| [NanoDet-Plus](https://github.com/opencv/opencv_zoo/tree/main/models/object_detection_nanodet) (object_detection_nanodet_2022nov.onnx, in `o3in/models`) | Finds people for auto framing where no face can be seen | Apache-2.0 |
| [whisper.cpp](https://github.com/ggml-org/whisper.cpp), [pywhispercpp](https://github.com/absadiki/pywhispercpp) | Turns speech into captions, on your computer | MIT |
| [Whisper speech model](https://github.com/openai/whisper) (downloaded on first use) | Recognises speech for captions | MIT |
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
| [Jetpack Compose, Material 3 and AndroidX Activity](https://developer.android.com/jetpack/androidx) (Android) | Draw the Android app's screens | Apache-2.0 |
