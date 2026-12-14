"""O3in as a desktop app: the same local interface, in its own window.

The server listens on a random free port on 127.0.0.1, protected by the per-run
API key, and stops when the window closes. If no native window system is available, the
interface opens in the default browser instead.
"""

from __future__ import annotations

import sys
import threading

from . import __version__, runtime

WINDOW = {"title": "O3in", "width": 1120, "height": 840, "min_size": (720, 560)}
# The window's colour before the page draws, matching each system's look (see index.html).
WINDOW_BG = {"dar": "#f5f5f7", "win": "#f3f3f3"}


def _active(queue) -> int:
    return sum(1 for j in queue.jobs() if j.status in ("queued", "analysing", "downloading"))


def _native_window(running) -> bool:
    """Show the interface in a native window; returns False if this system can't make one."""
    try:
        import webview  # pywebview: WebKit on macOS, Edge WebView2 on Windows, GTK/Qt on Linux
    except ImportError:
        return False
    window = webview.create_window(WINDOW["title"], running.url, width=WINDOW["width"],
                                   height=WINDOW["height"], min_size=WINDOW["min_size"],
                                   background_color=WINDOW_BG.get(sys.platform[:3], "#fafafa"), text_select=True)

    def closing():
        n = _active(running.queue)
        if not n:
            return True
        return window.create_confirmation_dialog(
            "Quit O3in?", f"{n} download{'s are' if n > 1 else ' is'} still running. Quitting stops "
                          f"{'them' if n > 1 else 'it'}; you can add the links again later.")

    window.events.closing += closing

    def choose_folder(current: str) -> str | None:
        """The system's own folder picker; None if the person cancels."""
        kind = getattr(getattr(webview, "FileDialog", None), "FOLDER", None) or getattr(webview, "FOLDER_DIALOG")
        picked = window.create_file_dialog(kind, directory=current)
        return (picked[0] if isinstance(picked, (list, tuple)) else picked) or None
    running.hooks["choose_folder"] = choose_folder

    def choose_video() -> str | None:
        """The system's own file picker, for a video to frame; None if the person cancels."""
        kind = getattr(getattr(webview, "FileDialog", None), "OPEN", None) or getattr(webview, "OPEN_DIALOG")
        picked = window.create_file_dialog(kind, allow_multiple=False,
                                           file_types=("Videos (*.mp4;*.mov;*.mkv;*.webm;*.m4v)", "All files (*.*)"))
        return (picked[0] if isinstance(picked, (list, tuple)) else picked) or None
    running.hooks["choose_video"] = choose_video
    try:
        # private_mode: the window keeps no cookies, cache or storage between runs.
        webview.start(private_mode=True)
    except Exception as e:  # no GUI backend (e.g. Linux without WebKitGTK or Qt)
        print(f"O3in couldn't open its window ({e}); using your browser instead.", file=sys.stderr)
        return False
    return True


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    runtime.ensure_std_streams()
    if argv[:1] == [runtime.GALLERY_DL_FLAG]:
        return runtime.run_gallery_dl(argv[1:])
    if argv[:1] == [runtime.CHECK_WINDOW_FLAG]:
        return runtime.check_window()
    if argv[:1] in (["--version"], ["-V"]):
        print(f"O3in {__version__}")
        return 0
    if argv and not argv[0].startswith("-psn_"):  # macOS may pass a process serial number
        from .cli import main as cli_main  # `O3in get <url>` etc. still work from a terminal
        return cli_main(argv)

    runtime.prepare_environment()
    from .config import Config
    from .web import start

    running = start(Config.load(), "127.0.0.1", 0)
    server = threading.Thread(target=running.serve_forever, name="o3in-server", daemon=True)
    server.start()
    try:
        if not _native_window(running):
            import webbrowser
            webbrowser.open(running.url)
            print(f"O3in is running at {running.url}  (Ctrl+C to stop)")
            server.join()
    except KeyboardInterrupt:
        pass
    finally:
        running.stop()
        running.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
