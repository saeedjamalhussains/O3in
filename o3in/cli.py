"""O3in command line interface."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from . import __version__, runtime, merge, urls
from .config import Config, data_dir
from .quality import Mode, Preferences, QualityUnavailable, parse_items, select


def _size(n) -> str:
    if not n:
        return "?"
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f}{unit}"
        n /= 1024
    return f"{n:.1f}TB"


def _prefs(a) -> Preferences:
    try:
        return _build_prefs(a)
    except ValueError as e:
        raise SystemExit(f"error: {e}") from None


def _build_prefs(a) -> Preferences:
    return Preferences(
        mode=Mode(a.mode), max_height=a.max_height, exact_height=a.height,
        dynamic_range=a.hdr, min_fps=a.fps, vcodec=a.vcodec, acodec=a.acodec,
        container=a.container, max_filesize=int(a.max_size * 1024 * 1024) if a.max_size else None,
        items=parse_items(a.items) if getattr(a, "items", None) else None,
    )


def _add_quality_args(p):
    p.add_argument("-m", "--mode", default=None, choices=[m.value for m in Mode])
    p.add_argument("--height", type=int, help="exact resolution, e.g. 2160 (no fallback)")
    p.add_argument("--max-height", type=int, help="best at or below this resolution")
    p.add_argument("--hdr", help="dynamic range: SDR, HLG, HDR10, HDR10+, DV")
    p.add_argument("--fps", type=float, help="minimum frame rate")
    p.add_argument("--vcodec", choices=["h264", "hevc", "vp9", "av1"])
    p.add_argument("--acodec", choices=["aac", "opus", "flac", "mp3"])
    p.add_argument("--container", choices=["mp4", "webm", "mkv", "m4a", "opus", "flac", "mka"])
    p.add_argument("--max-size", type=float, help="file size limit in MB")
    p.add_argument("--items", help="only these items of a carousel, gallery or playlist, e.g. 1,3,5-7 (see `o3in analyse`)")


def cmd_doctor(_a, _c) -> int:
    from .adapters import build_adapters
    print(f"O3in {__version__}")
    for name, ad in build_adapters().items():
        print(f"  {name:<11} {'ok' if ad.available() else 'MISSING (pip install ' + name + ')'}")
    ok = True
    for name, path, why in (("ffmpeg", merge.ffmpeg_path(), "needed to merge separate video+audio losslessly"),
                            ("ffprobe", merge.ffprobe_path(), "needed for technical verification")):
        if not path:
            print(f"  {name:<11} MISSING: {why}")
            continue
        try:  # prove it runs, not just that the file exists
            out = subprocess.run([path, "-version"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30, **runtime.no_window())
            version = out.stdout.split("\n", 1)[0].split(" Copyright")[0] if out.returncode == 0 else None
        except OSError:
            version = None
        ok &= version is not None
        print(f"  {name:<11} {path}  ({version or 'BROKEN: it would not start'})")
    deno = runtime.deno_path()
    try:
        out = subprocess.run([deno, "--version"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
                             **runtime.no_window()) if deno else None
        dver = out.stdout.split("\n", 1)[0] if out and out.returncode == 0 else None
    except OSError:
        dver = None
    print(f"  {'deno':<11} " + (f"{deno}  ({dver or 'BROKEN: it would not start'})" if deno
                                else "MISSING: some YouTube formats may be unavailable"))
    ok &= deno is None or dver is not None
    from .reframe import missing as frame_missing, face_finder_name
    why = frame_missing()
    finder = face_finder_name()
    print(f"  {'framing':<11} " + (f"ok ({finder})" if finder else "ok (no OpenCV: no face finding)") if not why else f"MISSING: {why}")
    from . import captions
    cwhy = captions.missing()
    print(f"  {'captions':<11} " + (f"MISSING: {cwhy}" if cwhy else ("ok (drawn by ffmpeg's libass)" if captions.libass() else "ok (drawn with Pillow; this ffmpeg has no libass)"
                    if captions.pillow() else "can't be drawn: this ffmpeg has no libass and Pillow isn't installed")
                                    + ("" if captions.model_ready() else f" (speech model downloads on first use, {captions.MODEL['size'] // 1_000_000} MB)")))
    print(f"  data dir    {data_dir()}")
    return 0 if ok else 1


def cmd_analyse(a, c) -> int:
    from .engine import Engine, EngineError
    eng = Engine(c)
    try:
        post = eng.analyse(a.url)
    except EngineError as e:
        print(f"error: {e}", file=sys.stderr)
        if e.detail:
            print(f"       ({e.detail})", file=sys.stderr)
        return 1
    if a.json:
        print(json.dumps(post.to_dict(), indent=2, default=str))
        return 0
    print(f"{post.platform} · {post.uploader or '?'} · {post.title or post.id}  [{post.adapter}]")
    for item in post.items:
        print(f"\n  item {item.index + 1}: {item.kind}")
        if item.image_url:
            print(f"    image {item.width or '?'}x{item.height or '?'}")
        for f in sorted(item.formats, key=lambda f: (f.has_video, f.video_key() if f.has_video else f.audio_key()), reverse=True):
            print(f"    {f.id:>8}  {f.label():<42} {f.ext or '':<5} {_size(f.filesize)}")
        if item.formats:
            try:
                s = select(item.formats, _prefs(a) if a.mode else Preferences())
                if post.adapter == "gallery-dl":
                    from .adapters.gallerydl import served_container
                    s.container = served_container(post, item.index) or s.container
                print(f"    -> default: {s.format_spec} into .{s.container}")
            except QualityUnavailable as e:
                print(f"    -> {e}")
    return 0


def cmd_get(a, c) -> int:
    from .engine import Engine
    from .queue import DownloadQueue
    raw = list(a.urls)
    if a.batch_file:
        raw += urls.extract_urls(Path(a.batch_file).read_text("utf-8"))
    if not raw and not sys.stdin.isatty():
        raw += urls.extract_urls(sys.stdin.read())
    if not raw:
        print("error: no URLs given", file=sys.stderr)
        return 2
    if a.output:
        c.download_dir = a.output
    a.mode = a.mode or c.default_mode
    prefs = _prefs(a)
    frames = _frames(a.frame)
    q = DownloadQueue(Engine(c), concurrency=a.jobs)
    jobs = [q.add(u, prefs, frames=frames, frame_opts=_frame_opts(a), only_framed=a.only_framed) for u in raw]
    last = ""
    while any(j.status not in ("done", "failed", "cancelled") for j in jobs):
        line = "  ".join(
            f"[{j.id}] {j.status}" + (f" {j.to_dict()['percent']}%" if j.to_dict()["percent"] is not None and j.status in ("downloading", "framing") else "")
            for j in jobs)
        if line != last and sys.stderr.isatty():
            print("\r" + line[:200].ljust(len(last)), end="", file=sys.stderr)
            last = line
        import time; time.sleep(0.3)
    if last:
        print(file=sys.stderr)
    q.shutdown()
    failed = 0
    for j in jobs:
        print(f"[{j.id}] {j.status.upper()}  {j.title or j.url}")
        for f in j.files:
            print(f"     {f}")
        for n in j.notes:
            print(f"     note: {n}")
        if j.error:
            failed += 1
            print(f"     error: {j.error}")
    return 1 if failed else 0


def _frames(text: str | None) -> list[str]:
    from .reframe import ASPECTS, missing
    if not text:
        return []
    frames = [f.strip() for f in text.replace(" ", ",").split(",") if f.strip()]
    bad = [f for f in frames if f not in ASPECTS]
    if bad:
        raise SystemExit(f"error: unknown shape {', '.join(bad)}. Choose from: {', '.join(ASPECTS)}")
    if missing():
        raise SystemExit(f"error: {missing()}")
    return frames


def _frame_opts(a) -> dict:
    return {"fit": a.fit, "sound": a.sound, "captions": a.captions, "quality": a.quality,
            "caption_language": a.caption_language, "caption_letters": a.caption_letters}


def _add_frame_args(p) -> None:
    from .reframe import FITS, QUALITIES, SOUNDS
    p.add_argument("--fit", choices=list(FITS), default="follow",
                   help="follow: crop around the subject (default); blur: the whole picture over blurred sides")
    p.add_argument("--sound", choices=list(SOUNDS), default="keep",
                   help="keep (default); even: the loudness social apps use; clean: even, with less background noise")
    p.add_argument("--quality", choices=list(QUALITIES), default="high",
                   help="of the new copies: high (default, 1080p), best (up to 4K, larger files), small (720p)")
    p.add_argument("--captions", action="store_true",
                   help="write what is said on the video, in time with the voice (whisper.cpp, on this computer; "
                        "downloads its speech model, about 190 MB, the first time), drawn into the picture")
    p.add_argument("--caption-language", default="", metavar="CODE",
                   help="language spoken, e.g. en, hi, te, ta, es (default: recognise it). Languages other than "
                        "English use a larger speech model, about 574 MB, downloaded the first time")
    p.add_argument("--caption-letters", choices=["native", "roman", "english"], default="native",
                   help="native: the language's own letters (default); roman: English letters, the way people "
                        "type in chats (Hinglish, Tinglish…); english: translated into English")


def cmd_frame(a, c) -> int:
    from .reframe import ReframeError, reframe
    frames = _frames(a.to) or ["9:16"]
    status = 0
    for f in a.files:
        def show(p, name=Path(f).name):
            if sys.stderr.isatty():
                print(f"\r{name}: framing {p * 100:.0f}%", end="", file=sys.stderr)
        try:
            made, notes = reframe(f, frames, progress=show, **_frame_opts(a))
        except (ReframeError, OSError) as e:
            print(f"\nerror: {f}: {e}", file=sys.stderr)
            status = 1
            continue
        if sys.stderr.isatty():
            print(file=sys.stderr)
        for m in made:
            print(m)
        for n in notes:
            print(f"note: {n}")
    return status


def cmd_signin(a, c) -> int:
    from . import signin
    chosen = dict(c.signin or {})
    if not a.platform:
        print("Sign-ins (O3in reads these from your browser on this computer; no passwords are stored):")
        for pid, (name, _home, _d, _s) in signin.PLATFORMS.items():
            b = chosen.get(pid)
            print(f"  {pid:<10} {('using ' + signin.browser_name(b)) if b else 'off (public posts only)'}")
        d = signin.default_browser()
        print(f"\nYour default browser: {signin.browser_name(d) or 'none supported found'}")
        print("Turn on:  o3in signin instagram          (uses your default browser)")
        print("Other browser:  o3in signin instagram firefox    Turn off:  o3in signin instagram off")
        return 0
    if a.platform not in signin.PLATFORMS:
        print(f"error: sign-in isn't available for '{a.platform}'. Choose from: {', '.join(signin.PLATFORMS)}", file=sys.stderr)
        return 2
    name = signin.platform_name(a.platform)
    if not a.browser:
        a.browser = signin.default_browser()
        if not a.browser:
            print("error: no supported browser found. Name one, e.g. o3in signin instagram firefox", file=sys.stderr)
            return 2
    if a.browser == "off":
        chosen.pop(a.platform, None)
        c.signin = chosen; c.save()
        print(f"O3in no longer uses a {name} sign-in.")
        return 0
    if a.browser not in signin.BROWSERS:
        print(f"error: unsupported browser '{a.browser}'. Choose from: {', '.join(signin.BROWSERS)}", file=sys.stderr)
        return 2
    print(f"First, log in to {name} in {signin.browser_name(a.browser)} if you haven't. Checking…")
    check = signin.check(a.platform, a.browser)
    print(check.message)
    if check.status != "ok":
        return 1
    chosen[a.platform] = a.browser
    c.signin = chosen; c.save()
    return 0


def cmd_serve(a, c) -> int:
    from .web import serve
    serve(c, host=a.host, port=a.port, open_browser=not a.no_browser)
    return 0


def cmd_config(a, c) -> int:
    if a.set:
        for kv in a.set:
            k, _, v = kv.partition("=")
            if k not in Config.__dataclass_fields__:
                print(f"unknown key: {k}", file=sys.stderr)
                return 2
            cur = getattr(c, k)
            if isinstance(cur, bool):
                v = v.lower() in ("1", "true", "yes", "on")
            elif isinstance(cur, int):
                v = int(v)
            setattr(c, k, v or None)
        c.save()
    print(json.dumps(c.__dict__, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="o3in", description="Download and archive media from YouTube, Instagram, Facebook, X, Reddit and Pinterest.")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("doctor", help="check installed components").set_defaults(fn=cmd_doctor)

    p = sub.add_parser("analyse", aliases=["info"], help="show every format the source offers")
    p.add_argument("url"); p.add_argument("--json", action="store_true"); _add_quality_args(p)
    p.set_defaults(fn=cmd_analyse)

    p = sub.add_parser("get", help="download one or more links")
    p.add_argument("urls", nargs="*")
    p.add_argument("-b", "--batch-file", help="text file containing links")
    p.add_argument("-o", "--output", help="download folder")
    p.add_argument("-j", "--jobs", type=int, help="concurrent downloads")
    _add_quality_args(p)
    p.add_argument("--frame", metavar="SHAPES", help="also make auto-framed versions of saved videos, e.g. 9:16,1:1 "
                   "(9:16 Reels/Shorts/TikTok, 4:5, 1:1, 16:9)")
    p.add_argument("--only-framed", action="store_true",
                   help="with --frame: save only the framed versions, not the video itself")
    _add_frame_args(p)
    p.set_defaults(fn=cmd_get)

    p = sub.add_parser("frame", help="auto-frame a video into other shapes (vertical for Reels, square…)")
    p.add_argument("files", nargs="+", help="video files")
    p.add_argument("--to", metavar="SHAPES", default="9:16", help="shapes to make, e.g. 9:16,4:5,1:1,16:9 (default 9:16)")
    _add_frame_args(p)
    p.set_defaults(fn=cmd_frame)

    p = sub.add_parser("signin", help="use your browser's sign-in for a platform (stories, private accounts you follow)")
    p.add_argument("platform", nargs="?", help="instagram, facebook, x, youtube, reddit or pinterest")
    p.add_argument("browser", nargs="?", help="leave out to use your default browser; or chrome, safari, firefox, edge, brave, ..., or 'off'")
    p.set_defaults(fn=cmd_signin)

    p = sub.add_parser("serve", help="open the local web interface")
    p.add_argument("--host", default="127.0.0.1"); p.add_argument("--port", type=int, default=8733)
    p.add_argument("--no-browser", action="store_true")
    p.set_defaults(fn=cmd_serve)

    p = sub.add_parser("app", help="open O3in in its own window (needs: pip install 'o3in[app]')")
    p.set_defaults(fn=lambda a, c: __import__("o3in.app", fromlist=["main"]).main([]))

    p = sub.add_parser("config", help="show or change settings")
    p.add_argument("--set", nargs="*", metavar="KEY=VALUE")
    p.set_defaults(fn=cmd_config)

    a = ap.parse_args(argv)
    runtime.prepare_environment()  # find ffmpeg even when PATH is minimal
    return a.fn(a, Config.load())


if __name__ == "__main__":
    raise SystemExit(main())
