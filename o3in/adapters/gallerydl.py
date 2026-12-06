"""gallery-dl backed adapter: Pinterest pins, Reddit image posts/galleries and image/carousel posts.

gallery-dl is invoked as a subprocess, which keeps its licence boundary clean
and isolates crashes. Images are saved byte-for-byte as served (no conversion).
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path

from .. import merge, runtime, signin
from ..quality import MediaFormat

from .base import Adapter, AdapterError, BrowserFor, DownloadRequest, MediaItem, PostInfo, ProgressFn

IMAGE_EXTS = {"jpg", "jpeg", "png", "webp", "avif", "heic", "heif", "gif"}
VIDEO_EXTS = {"mp4", "webm", "mov", "m4v", "m3u8"}


def _cmd() -> list[str] | None:
    if runtime.android():  # one process only: gallery-dl runs inside it (see _run_here)
        return ["<in-process>"] if importlib.util.find_spec("gallery_dl") is not None else None
    if runtime.frozen():  # the desktop app carries gallery-dl inside itself
        return [sys.executable, runtime.GALLERY_DL_FLAG]
    exe = shutil.which("gallery-dl")
    if exe:
        return [exe]
    if importlib.util.find_spec("gallery_dl") is not None:
        return [sys.executable, "-m", "gallery_dl"]
    return None


_HERE = threading.Lock()


def _run_here(args: list[str]) -> subprocess.CompletedProcess:
    """Run gallery-dl inside this process, where starting another one isn't possible (Android).
    One at a time: gallery-dl keeps its settings, arguments and output in shared globals."""
    import contextlib
    import io
    import logging
    import gallery_dl
    from gallery_dl import config as gconfig
    out, err = io.StringIO(), io.StringIO()
    with _HERE:
        handlers, argv = list(logging.root.handlers), sys.argv
        gconfig.clear()  # nothing from an earlier run (its folder, its --range) carries over
        sys.argv = ["gallery-dl", *args]
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                try:
                    code = gallery_dl.main() or 0
                except SystemExit as e:
                    code = e.code if isinstance(e.code, int) else 1
        finally:
            sys.argv = argv
            logging.root.handlers[:] = handlers
            gconfig.clear()
    return subprocess.CompletedProcess(args, code, out.getvalue(), err.getvalue())


def parse_dump(lines: list) -> tuple[dict, list[dict]]:
    """gallery-dl --dump-json emits [[2, meta], [3, url, meta], ...]."""
    post_meta: dict = {}
    files: list[dict] = []
    for entry in lines:
        if not isinstance(entry, list) or not entry:
            continue
        if entry[0] == 2 and len(entry) > 1:
            post_meta = entry[1] or {}
        elif entry[0] == 3 and len(entry) > 2:
            files.append({"url": entry[1], **(entry[2] or {})})
    if not post_meta and files:
        post_meta = files[0]
    return post_meta, files


def _fps(rate: str | None) -> float | None:
    try:
        num, den = (rate or "").split("/")
        return round(int(num) / int(den), 3) if int(den) else None
    except ValueError:
        return None


def _int(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def dash_formats(manifest: str, index: int) -> list[MediaFormat]:
    """Every stream listed in a DASH manifest (Instagram ships the best quality this way)."""
    import xml.etree.ElementTree as ET
    try:
        root = ET.fromstring(manifest)
    except ET.ParseError:
        return []
    tag = lambda el: el.tag.rsplit("}", 1)[-1]
    out: list[MediaFormat] = []
    for aset in (el for el in root.iter() if tag(el) == "AdaptationSet"):
        for rep in (el for el in aset if tag(el) == "Representation"):
            a = {**aset.attrib, **rep.attrib}
            mime = a.get("mimeType") or a.get("contentType") or ""
            codecs = a.get("codecs")
            is_video = mime.startswith("video") or bool(a.get("width"))
            out.append(MediaFormat(
                id=f"file{index}-{a.get('id') or len(out)}", ext="mp4" if "mp4" in mime else (mime.split("/")[-1] or None),
                width=_int(a.get("width")) if is_video else None, height=_int(a.get("height")) if is_video else None,
                fps=_fps(a.get("frameRate")) if a.get("frameRate") and "/" in a.get("frameRate") else _int(a.get("frameRate")),
                vcodec=codecs if is_video else "none", acodec="none" if is_video else codecs,
                tbr=(_int(a.get("bandwidth")) or 0) / 1000 or None,
                asr=None if is_video else _int(a.get("audioSamplingRate")), note="dash",
            ))
    return out


def video_format(url: str, index: int, ext: str, width=None, height=None) -> MediaFormat:
    """gallery-dl hands over a single finished video file. Read its real streams with
    ffprobe so the video is described honestly; it is saved exactly as served."""
    fmt = MediaFormat(id=f"file{index}", ext=ext or "mp4", width=width, height=height,
                      vcodec="unknown", note="as served")
    try:
        streams = merge.probe(url, timeout=20)
    except Exception:
        return fmt
    if streams["video"]:
        v = streams["video"][0]
        fmt.vcodec = v.codec or "unknown"
        fmt.width, fmt.height = v.width or width, v.height or height
        fmt.fps = _fps(v.fps)
    if streams["audio"]:
        a = streams["audio"][0]
        fmt.acodec = a.codec
        fmt.asr = int(a.sample_rate) if a.sample_rate else None
        fmt.audio_channels = a.channels
    return fmt


def served_container(post: PostInfo, index: int) -> str | None:
    """gallery-dl saves each file in the container the platform serves (e.g. Instagram: mp4)."""
    ext = next((f.get("extension") for n, f in enumerate(post.raw.get("files") or []) if n == index), None)
    return (ext or "").lower() or None


def story_kind(meta: dict, url: str) -> str | None:
    sub = str(meta.get("subcategory") or "")
    if sub == "highlights" or "/stories/highlights/" in url or "/s/" in url:
        return "highlight"
    if sub == "stories" or "/stories/" in url:
        return "story"
    return None


def story_title(kind: str, uploader: str | None, timestamp: int | None) -> str:
    """e.g. "Story of someone · 4 Dec 2026, 14.27" (local time; '.' keeps it filename-safe)."""
    title = f"{kind.capitalize()} of {uploader or 'unknown'}"
    if timestamp:
        when = datetime.fromtimestamp(timestamp)
        title += f" · {when.day} {when:%b %Y, %H.%M}"
    return title


class GalleryDlAdapter(Adapter):
    name = "gallery-dl"

    def __init__(self, browser_for: BrowserFor | None = None):
        self.browser_for = browser_for or (lambda platform: None)

    def available(self) -> bool:
        return _cmd() is not None

    def _run(self, args: list[str], timeout: int = 600, platform: str | None = None) -> subprocess.CompletedProcess:
        base = _cmd()
        if base is None:
            raise AdapterError("gallery-dl is not installed (pip install gallery-dl)")
        # --config-ignore: never pick up a gallery-dl config that holds saved logins or cookies.
        # The only sign-in used is the browser the person chose for this platform.
        browser = self.browser_for(platform) if platform else None
        auth = signin.gallerydl_args(browser, platform) if browser else []
        if runtime.android():
            # No cache file of sessions or tokens: nothing is kept between downloads on the phone.
            return _run_here(["--config-ignore", "--no-colors", "-o", "cache.file=null"] + auth + args)
        env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}  # Windows defaults to a legacy code page
        return subprocess.run(base + ["--config-ignore", "--no-colors"] + auth + args,
                              capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=timeout, env=env, **runtime.no_window())

    def analyse(self, url: str, platform: str) -> PostInfo:
        # output.private: include the stream manifest gallery-dl hands to yt-dlp, so the real
        # video and audio streams can be shown.
        proc = self._run(["-o", "output.private=true", "--dump-json", "--", url], timeout=120, platform=platform)
        if proc.returncode != 0 and not proc.stdout.strip():
            raise AdapterError(proc.stderr.strip().splitlines()[-1] if proc.stderr.strip() else "gallery-dl failed")
        try:
            data = json.loads(proc.stdout or "[]")
        except json.JSONDecodeError as e:
            raise AdapterError("Could not read gallery-dl output") from e
        meta, files = parse_dump(data)
        if not files:
            raise AdapterError("No downloadable media found (it may be private or removed).")
        items = []
        for i, f in enumerate(files):
            ext = (f.get("extension") or "").lower()
            kind = "video" if ext in VIDEO_EXTS else "image"
            # For videos, show the still frame the platform provides rather than the video file.
            still = f["url"] if kind == "image" else (f.get("display_url") or f.get("thumbnail") or None)
            formats: list[MediaFormat] = []
            if kind == "video":
                manifest = f.get("_ytdl_manifest_data")
                formats = dash_formats(manifest, i) if isinstance(manifest, str) else []
                if not formats:
                    direct = f.get("video_url") or (f["url"] if not f["url"].startswith("ytdl:") else None)
                    formats = [video_format(direct, i, ext, f.get("width"), f.get("height"))] if direct else [
                        MediaFormat(id=f"file{i}", ext=ext or "mp4", width=f.get("width"), height=f.get("height"),
                                    vcodec="unknown", note="as served")]
            items.append(MediaItem(index=i, kind=kind, formats=formats, image_url=still,
                                   width=f.get("width"), height=f.get("height"),
                                   source_id=str(f.get("id") or "")))
        title = meta.get("title") or meta.get("grid_title") or meta.get("description") or meta.get("content")
        pinner = meta.get("pinner")
        user = meta.get("user")
        uploader = (meta.get("username") or (pinner.get("username") if isinstance(pinner, dict) else None)
                    or (user.get("username") if isinstance(user, dict) else None))
        timestamp = None
        for key in ("post_date", "date"):
            try:
                timestamp = int(datetime.strptime(str(meta.get(key)), "%Y-%m-%d %H:%M:%S")
                                .replace(tzinfo=timezone.utc).timestamp())
                break
            except (TypeError, ValueError):
                continue
        stills = [it.image_url for it in items if it.image_url]
        post_id = str(meta.get("id") or meta.get("post_id") or "")
        skind = story_kind(meta, url)
        if skind and not title:
            title = story_title(skind, uploader, timestamp)
            post_id = str(files[0].get("media_id") or post_id)
        return PostInfo(
            url=url, platform=platform, id=post_id,
            title=(title or "")[:200] or None, uploader=uploader,
            timestamp=timestamp, description=meta.get("description") or meta.get("content"),
            tags=[t if isinstance(t, str) else str(t) for t in (meta.get("tags") or meta.get("hashtags") or [])],
            thumbnails=stills[:1], items=items, adapter="gallery-dl", raw={"meta": meta, "files": files},
        )

    def download(self, req: DownloadRequest, progress: ProgressFn | None = None) -> list[Path]:
        req.dest_dir.mkdir(parents=True, exist_ok=True)
        before = set(req.dest_dir.iterdir())
        name = req.basename.replace("{", "{{").replace("}", "}}")
        multi = len(req.post.items) > 1
        fname = f"{name} ({{num}}).{{extension}}" if multi else f"{name}.{{extension}}"
        pick = ["--range", ",".join(str(i + 1) for i in req.items)] if req.items is not None else []
        proc = self._run(["-D", str(req.dest_dir), "-f", fname, "--no-part", *pick, "--", req.post.url], platform=req.post.platform)
        if proc.returncode != 0:
            raise AdapterError(proc.stderr.strip().splitlines()[-1] if proc.stderr.strip() else "gallery-dl failed")
        if progress:
            progress({"status": "finished"})
        return sorted(p for p in req.dest_dir.iterdir() if p not in before and p.is_file())
