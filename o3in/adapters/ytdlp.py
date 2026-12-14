"""yt-dlp backed adapter: YouTube, Instagram, Facebook, X, Reddit (video posts)."""

from __future__ import annotations

import copy
from pathlib import Path

from .. import runtime, merge, signin
from ..quality import SILENT as SILENT_NOTE, MediaFormat, compatible_containers, from_ytdlp, joinable
from .base import Adapter, AdapterError, BrowserFor, DownloadRequest, MediaItem, PostInfo, ProgressFn


def _whole_file(item: MediaItem) -> MediaFormat | None:
    """The best version of this item that already holds picture and sound in one file."""
    whole = [f for f in item.formats if f.is_muxed and joinable(f)]
    return max(reversed(whole), key=MediaFormat.video_key) if whole else None


def _yt_dlp():
    try:
        import yt_dlp  # noqa: F401
        return yt_dlp
    except ImportError as e:  # pragma: no cover
        raise AdapterError("yt-dlp is not installed (pip install yt-dlp)") from e


class _Quiet:
    def debug(self, msg): pass
    def info(self, msg): pass
    def warning(self, msg): pass
    def error(self, msg): pass


MANIFEST_EXTS = {"mpd", "m3u8", "m3u", "f4m", "ism", "ismc"}


def _usable_formats(info: dict) -> list:
    out = []
    for f in info.get("formats") or []:
        if f.get("has_drm"):
            continue  # O3in never attempts DRM circumvention
        if f.get("ext") == "mhtml" or (f.get("format_note") or "").lower() == "storyboard":
            continue
        if f.get("ext") in MANIFEST_EXTS and f.get("protocol") in (None, "http", "https"):
            continue  # a playlist/manifest file offered as if it were media; not the media itself
        out.append(from_ytdlp(f))
    return out


def info_to_post(info: dict, url: str, platform: str) -> PostInfo:
    entries = [e for e in (info.get("entries") or []) if e] if info.get("_type") == "playlist" else [info]
    items: list[MediaItem] = []
    for i, e in enumerate(entries):
        fmts = _usable_formats(e)
        if fmts:
            kind = "video" if any(f.has_video for f in fmts) else "audio"
            items.append(MediaItem(index=i, kind=kind, formats=fmts, source_id=e.get("id"),
                                   width=e.get("width"), height=e.get("height")))
        elif e.get("url") or e.get("thumbnail"):
            items.append(MediaItem(index=i, kind="image", image_url=e.get("url") or e.get("thumbnail"),
                                   source_id=e.get("id")))
    if entries and all(not (e.get("formats")) for e in entries) and not items:
        raise AdapterError("No downloadable media found (it may be private, removed or DRM-protected).")
    thumbs = [t["url"] for t in (info.get("thumbnails") or []) if t.get("url")]
    subs = {lang: [s.get("ext") for s in lst] for lang, lst in (info.get("subtitles") or {}).items()}
    return PostInfo(
        url=url, platform=platform, id=str(info.get("id") or ""),
        title=info.get("title"), uploader=info.get("uploader") or info.get("channel"),
        uploader_url=info.get("uploader_url") or info.get("channel_url"),
        timestamp=info.get("timestamp"), description=info.get("description"),
        tags=list(info.get("tags") or []), duration=info.get("duration"),
        thumbnails=thumbs[-1:] if thumbs else [], subtitles=subs, items=items,
        adapter="yt-dlp", raw=info,
    )


NO_REUSE = {"youtube"}
ANON_KEY = "o3in_anonymous"  # set on posts analysed without the sign-in; downloads match it
NO_SOUND = "This post has no sound: the site only offers it as a silent video."
_NO_STREAMS = ("requested format is not available", "only images are available", "no video formats found")
_SIGNIN_UNREADABLE = ("cookies database",)  # from _ydl when the browser's cookies can't be read
# The platform rejected the signed-in request itself: YouTube's bot check when the borrowed browser
# sign-in is stale or rotated, expired cookies, refused stream links. A public post still works
# without the sign-in, so these retry anonymously (anything really private fails there too).
_SIGNIN_REJECTED = ("not a bot", "cookies are no longer valid", "http error 403", "sign in", "log in", "login")
_FALLBACK = _NO_STREAMS + _SIGNIN_UNREADABLE + _SIGNIN_REJECTED
PUBLIC_COPY_NOTE = "Saved the public version: your sign-in didn't work for this video."


def _should_fall_back(e: Exception) -> bool:
    t = str(e).lower()
    return any(m in t for m in _FALLBACK)


def _has_streams(post: PostInfo) -> bool:
    return any(f.has_video or f.has_audio for i in post.items for f in i.formats)


class YtDlpAdapter(Adapter):
    name = "yt-dlp"

    def __init__(self, browser_for: BrowserFor | None = None):
        # Returns the browser whose sign-in the person chose for a platform, or None (anonymous).
        self.browser_for = browser_for or (lambda platform: None)

    def available(self) -> bool:
        try:
            _yt_dlp()
            return True
        except AdapterError:
            return False

    def _base_opts(self, platform: str | None = None) -> dict:
        opts = {"quiet": True, "no_warnings": True, "logger": _Quiet(), "noprogress": True,
                "retries": 10, "fragment_retries": 10, "continuedl": True,
                "socket_timeout": 30, "restrictfilenames": False, "windowsfilenames": True,
                "no_color": True,
                # Never use saved passwords or cookie files; only the browser sign-in
                # the person explicitly turned on for this platform.
                "cookiefile": None, "cookiesfrombrowser": None, "usenetrc": False,
                "username": None, "password": None,
                # Run YouTube's JavaScript with Deno (the app's own copy), using the solver from
                # the installed yt-dlp-ejs package; never download code at run time.
                "js_runtimes": {"deno": {"path": deno}} if (deno := runtime.deno_path()) else {"deno": {}},
                "remote_components": []}
        if runtime.android():
            opts["cachedir"] = False  # keep nothing between downloads on the phone
        return opts

    def _ydl(self, opts: dict, platform: str | None):
        """A YoutubeDL that holds only this platform's sign-in cookies (if sign-in is on)."""
        ydl = _yt_dlp().YoutubeDL(opts)
        browser = self.browser_for(platform) if platform else None
        if browser:
            try:
                cookies = signin.platform_cookies(platform, browser)
            except Exception as e:
                ydl.close()
                raise AdapterError(f"Couldn't read the {signin.browser_name(browser)} cookies database: {e}") from e
            for c in cookies:
                ydl.cookiejar.set_cookie(c)
        return ydl

    def _analyse(self, url: str, platform: str, anonymous: bool) -> PostInfo:
        yt_dlp = _yt_dlp()
        with self._ydl({**self._base_opts(platform), "skip_download": True}, None if anonymous else platform) as ydl:
            try:
                info = ydl.extract_info(url, download=False)
            except yt_dlp.utils.DownloadError as e:
                raise AdapterError(str(e).replace("ERROR: ", "")) from e
            info = ydl.sanitize_info(info)
        post = info_to_post(info, url, platform)
        if anonymous:
            post.raw[ANON_KEY] = True
        return post

    def analyse(self, url: str, platform: str) -> PostInfo:
        signed_in = bool(self.browser_for(platform))
        try:
            post = self._analyse(url, platform, anonymous=False)
            if not signed_in or _has_streams(post):
                return post
            first: Exception | PostInfo = post
        except AdapterError as e:
            if not (signed_in and _should_fall_back(e)):
                raise
            first = e
        # Signed in, but the platform served this account no downloadable streams (YouTube does
        # this for some logged-in accounts), or the browser's sign-in couldn't be read. Public
        # posts still work without the sign-in; anything private still reports the real problem.
        try:
            post = self._analyse(url, platform, anonymous=True)
            if _has_streams(post):
                return post
        except AdapterError:
            pass
        if isinstance(first, Exception):
            raise first
        return first

    def _fetch(self, url: str, platform: str, fmt_id: str, outtmpl: str, item_no: int | None,
               progress: ProgressFn | None, extra: dict | None = None, info: dict | None = None,
               anonymous: bool = False) -> Path:
        yt_dlp = _yt_dlp()
        result: dict = {}

        def hook(d):
            if d.get("status") == "finished":
                result["path"] = d.get("filename")
            if progress:
                progress({k: d.get(k) for k in ("status", "downloaded_bytes", "total_bytes",
                                                 "total_bytes_estimate", "speed", "eta")})

        opts = {**self._base_opts(platform), "format": fmt_id, "outtmpl": outtmpl,
                "progress_hooks": [hook], **(extra or {})}
        if item_no is not None:
            opts["playlist_items"] = str(item_no)
        with self._ydl(opts, None if anonymous else platform) as ydl:
            try:
                if info:
                    # Reuse what analyse already fetched: no second round-trip to the platform.
                    try:
                        info = ydl.process_ie_result(copy.deepcopy(info), download=True)
                    except yt_dlp.utils.DownloadError:
                        result.clear()  # links may have expired; fetch fresh ones once
                        info = ydl.extract_info(url, download=True)
                else:
                    info = ydl.extract_info(url, download=True)
            except yt_dlp.utils.DownloadError as e:
                raise AdapterError(str(e).replace("ERROR: ", "")) from e
            if "path" not in result:
                target = info["entries"][0] if info.get("_type") == "playlist" else info
                result["path"] = ydl.prepare_filename(target)
        return Path(result["path"])

    @staticmethod
    def _join(v: Path, a: Path, dest: Path, stem: str, sel, chosen: bool) -> Path:
        """Join picture and sound in the chosen container; if that fails, in any other container
        that holds both as they are (unless the person picked the file type), so a video is only
        ever left apart from its sound when no container can take them."""
        tries = [sel.container] + ([] if chosen else
                                   [c for c in compatible_containers(sel.video, sel.audio) if c != sel.container])
        first = None
        for c in tries:
            try:
                out = merge.merge_lossless(v, a, dest / f"{stem}.{c}", c)
            except merge.MergeError as e:
                first = first or e
                continue
            if c != sel.container:
                sel.notes.append(f"Saved as .{c}: joining into .{sel.container} didn't work.")
                sel.container = c
            return out
        raise first or merge.MergeError("couldn't join the picture and sound")

    def download(self, req: DownloadRequest, progress: ProgressFn | None = None) -> list[Path]:
        anon = bool(req.post.raw.get(ANON_KEY))
        try:
            return self._download(req, progress, anon)
        except AdapterError as e:
            # Signed-in download refused (e.g. YouTube's bot check on a stale browser sign-in):
            # a public video downloads fine without it, so try once more anonymously.
            if anon or not self.browser_for(req.post.platform) or not _should_fall_back(e):
                raise
        files = self._download(req, progress, True)
        for sel in req.selections.values():
            if PUBLIC_COPY_NOTE not in sel.notes:
                sel.notes.append(PUBLIC_COPY_NOTE)
        return files

    def _download(self, req: DownloadRequest, progress: ProgressFn | None, anon: bool) -> list[Path]:
        req.dest_dir.mkdir(parents=True, exist_ok=True)
        multi = len(req.post.items) > 1
        saved: list[Path] = []
        # Reuse the info from analyse (like --load-info-json) to skip a second round-trip. Not for
        # YouTube: its stream links only work in the session that fetched them.
        info = req.post.raw if req.post.raw and req.post.platform not in NO_REUSE else None
        for item in req.post.items:
            sel = req.selections.get(item.index)
            if sel is None:
                continue
            stem = f"{req.basename} ({item.index + 1})" if multi else req.basename
            item_no = item.index + 1 if req.post.raw.get("_type") == "playlist" else None
            safe_stem = stem.replace("%", "%%")  # yt-dlp output templates use %
            tmpl = str(req.dest_dir / f"{safe_stem}.%(format_id)s.part-o3in.%(ext)s")

            if sel.needs_merge:
                v = self._fetch(req.post.url, req.post.platform, sel.video.id, tmpl, item_no, progress, info=info, anonymous=anon)
                a = self._fetch(req.post.url, req.post.platform, sel.audio.id, tmpl, item_no, progress, info=info, anonymous=anon)
                try:
                    out = self._join(v, a, req.dest_dir, stem, sel, req.container_chosen)
                    v.unlink(missing_ok=True)
                    a.unlink(missing_ok=True)
                    saved.append(out)
                except merge.MergeError as e:
                    # A video saved apart from its sound looks silent (on a phone it is). Take the
                    # version that already has its sound instead, if the site offers one.
                    whole = _whole_file(item)
                    if whole is not None:
                        try:
                            p = self._fetch(req.post.url, req.post.platform, whole.id, tmpl, item_no, progress,
                                            info=info, anonymous=anon)
                        except Exception:
                            p = None
                        if p is not None:
                            final = req.dest_dir / f"{stem}{p.suffix}"
                            p.replace(final)
                            saved.append(final)
                            v.unlink(missing_ok=True)
                            a.unlink(missing_ok=True)
                            sel.notes.append(f"{e}. Saved the version that already has its sound instead.")
                            continue
                    sel.notes.append(str(e))
                    for p, tag in ((v, "video"), (a, "audio")):
                        final = req.dest_dir / f"{stem}.{tag}{p.suffix}"
                        p.replace(final)
                        saved.append(final)
            else:
                fmt = sel.video or sel.audio
                p = self._fetch(req.post.url, req.post.platform, fmt.id, tmpl, item_no, progress, info=info, anonymous=anon)
                sound = merge.sound_of(p) if fmt.has_video else None
                if sel.video is None and fmt.has_video:
                    # Audio only, but the source only has combined files: copy the audio track out.
                    if sound == "":
                        p.unlink(missing_ok=True)
                        raise AdapterError(NO_SOUND)
                    # Sites rarely say which codec a combined file's sound is; now that it's here,
                    # save it in the file type that codec plays from everywhere (AAC -> .m4a), not
                    # in Matroska, which QuickTime and Music can't open.
                    ext = sel.container
                    if sound and (not ext or ext == "mka") and not req.container_chosen:
                        ext = merge.AUDIO_HOME.get(sound, ext)
                    out = req.dest_dir / f"{stem}.{ext or 'mka'}"
                    try:
                        merge.extract_audio_lossless(p, out)
                        p.unlink(missing_ok=True)
                        saved.append(out)
                        continue
                    except merge.MergeError as e:
                        sel.notes.append(str(e))
                elif sel.video is not None and sound == "" and not sel.video_only and SILENT_NOTE not in sel.notes:
                    sel.notes.append(SILENT_NOTE)
                final = req.dest_dir / f"{stem}{p.suffix}"
                p.replace(final)
                saved.append(final)

        if req.write_subtitles or req.write_thumbnail:
            extra = {"skip_download": True, "writesubtitles": req.write_subtitles,
                     "subtitleslangs": ["all", "-live_chat"], "writethumbnail": req.write_thumbnail,
                     "ignore_no_formats_error": True}
            # Reuse a format id we know exists; generic names like "best" may not.
            known = next((s.video or s.audio for s in req.selections.values() if s.video or s.audio), None)
            fmt = known.id if known else "bv*+ba/b/bv*/ba"
            try:
                self._fetch(req.post.url, req.post.platform, fmt, str(req.dest_dir / f"{req.basename.replace('%', '%%')}.%(ext)s"),
                            None, None, extra, info=info, anonymous=anon)
            except AdapterError:
                pass  # side assets are best-effort
        return saved
