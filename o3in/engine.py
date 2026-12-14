"""Unified extraction engine: validate -> analyse -> select -> download -> verify -> archive."""

from __future__ import annotations

import shutil
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from . import access, signin, urls
from .adapters.gallerydl import served_container
from .adapters import ROUTES, AdapterError, DownloadRequest, PostInfo, build_adapters
from .archive import write_post_metadata
from .config import Config
from .quality import ContainerIncompatible, Mode, Preferences, QualityUnavailable, Selection, select
from .sanitize import render_template, safe_join


class EngineError(Exception):
    """`reason` is a stable code (see access.MESSAGES); `detail` is the cleaned tool output.
    `platform` and `browser` say which sign-in (if any) applies, so interfaces can offer to fix it."""

    def __init__(self, message: str, reason: str = "error", detail: str | None = None,
                 platform: str | None = None, browser: str | None = None):
        super().__init__(message)
        self.reason = reason
        self.detail = detail
        self.platform = platform
        self.browser = browser

    def to_dict(self) -> dict:
        d = {"error": str(self), "reason": self.reason, "detail": self.detail}
        if self.platform:
            d.update(platform=self.platform, platform_name=signin.platform_name(self.platform),
                     browser=self.browser, browser_name=signin.browser_name(self.browser) or None,
                     can_sign_in=self.platform in signin.PLATFORMS and (
                         self.reason in access.NEEDS_SIGNIN or self.reason == "signin_failed"))
            if self.reason == "signin_failed" and self.browser and signin.macos_blocked(self.browser):
                d["fix"] = "full_disk_access"
        return d


@dataclass
class DownloadResult:
    post: PostInfo
    files: list[Path] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"post": self.post.to_dict(), "files": [str(f) for f in self.files],
                "notes": self.notes}


class Engine:
    def __init__(self, config: Config | None = None):
        self.config = config or Config.load()
        self.adapters = build_adapters(self.browser_for)

    def browser_for(self, platform: str | None) -> str | None:
        """The browser whose sign-in the person turned on for this platform, if any."""
        b = (self.config.signin or {}).get(platform or "")
        return b if b in signin.BROWSERS else None

    def _fail(self, reason: str, platform: str, detail: str | None = None) -> EngineError:
        browser = self.browser_for(platform)
        pname, bname = signin.platform_name(platform), signin.browser_name(browser) or None
        if reason == "signin_failed" and browser:
            msg = f"O3in couldn't read your {bname} sign-in. {signin.unreadable_help(browser)}"
        else:
            msg = access.message(reason, pname if platform in signin.PLATFORMS else None, bname)
        return EngineError(msg, reason, detail, platform, browser)

    # ------------------------------------------------------------ analyse
    def analyse(self, raw_url: str) -> PostInfo:
        try:
            src = urls.validate(raw_url)
        except urls.InvalidURL as e:
            raise EngineError(str(e), "invalid_url") from e
        what = urls.signin_only_reason(src.platform, src.url)
        if what and not self.browser_for(src.platform):
            # Stories etc. are never visible anonymously: say so without hitting the platform.
            e = self._fail("login_required", src.platform)
            e.args = (f"{what} are only visible when you're signed in. Log in to "
                      f"{signin.platform_name(src.platform)} in your browser, then let O3in use that sign-in.",)
            raise e
        signed_in = bool(self.browser_for(src.platform))
        route = ROUTES.get(src.platform, ROUTES["generic"])
        if what:
            # Stories and highlights: gallery-dl reads them reliably with a sign-in, while
            # yt-dlp's story reader often gets an empty answer for live stories.
            route = tuple(sorted(route, key=lambda n: n != "gallery-dl"))
        reasons, details = [], []
        for name in route:
            adapter = self.adapters[name]
            if not adapter.available():
                reasons.append("missing_tool"); details.append(f"{name}: not installed")
                continue
            try:
                post = adapter.analyse(src.url, src.platform)
            except AdapterError as e:
                msg = access.clean(str(e))
                reason = access.classify(msg)
                reasons.append(reason); details.append(f"{name}: {msg}")
                if reason in access.NOT_PUBLIC and not (what and signed_in):
                    break  # no anonymous extractor can see it; don't let a vaguer fallback hide why
                continue
            if post.items:
                return post
            reasons.append("unsupported"); details.append(f"{name}: no media found")
        reason = access.most_relevant(reasons)
        if what and signed_in and reason in ("login_required", "not_public", "unsupported"):
            # Signed in, and the platform answered but returned no story. For stories that means
            # the story expired (24h) or the account's stories aren't visible to this account,
            # not that the sign-in failed. Don't send people to fix a sign-in that works.
            pname = signin.platform_name(src.platform)
            raise EngineError(
                f"This {what.replace('stories', 'story').replace('highlights', 'highlight')} isn't available any more, or your account can't see it. "
                f"Stories disappear after 24 hours, and private accounts' stories are only visible if you follow them. "
                f"Open it in {pname} to check it's still there.",
                "story_unavailable", " | ".join(details), src.platform, self.browser_for(src.platform))
        raise self._fail(reason, src.platform, " | ".join(details))

    # ------------------------------------------------------------- select
    def plan(self, post: PostInfo, prefs: Preferences) -> tuple[dict[int, Selection], list[str]]:
        selections: dict[int, Selection] = {}
        notes: list[str] = []
        if post.adapter == "gallery-dl" and prefs.mode in (Mode.CUSTOM, Mode.BALANCED, Mode.DATA_SAVER,
                                                            Mode.VIDEO_ONLY, Mode.AUDIO_ONLY):
            raise EngineError("This post is only offered as the original files, so that's how O3in saves it. "
                              "Choose Original or Complete post.")
        chosen = [i for i in post.items if prefs.wants(i.index)]
        if not chosen:
            raise EngineError("None of the chosen items are in this post. Choose at least one item.")
        for item in chosen:
            if item.kind == "image" or not item.formats:
                continue
            if prefs.mode == Mode.IMAGES_ONLY:
                continue
            try:
                selections[item.index] = select(item.formats, prefs)
                if post.adapter == "gallery-dl":
                    selections[item.index].container = served_container(post, item.index) or selections[item.index].container
            except (QualityUnavailable, ContainerIncompatible) as e:
                avail = getattr(e, "available", None) or getattr(e, "compatible", None) or []
                raise EngineError(f"Item {item.index + 1}: {e}" + (f" Available: {', '.join(avail)}" if avail else "")) from e
        some = "The chosen items have" if prefs.items is not None else "This post has"
        if prefs.mode == Mode.VIDEO_ONLY and not selections:
            raise EngineError(f"{some} no video.")
        if prefs.mode == Mode.IMAGES_ONLY and not any(i.kind == "image" for i in chosen):
            raise EngineError(f"{some} no images.")
        return selections, notes

    # ----------------------------------------------------------- download
    def _paths(self, post: PostInfo, root: str | None = None) -> tuple[Path, str]:
        date = (datetime.fromtimestamp(post.timestamp, tz=timezone.utc).strftime("%Y-%m-%d")
                if post.timestamp else "undated")
        fields = {"platform": post.platform, "uploader": post.uploader, "id": post.id,
                  "title": (post.title or post.id or "untitled")[:120], "date": date}
        folder = render_template(self.config.folder_template, fields) if self.config.folder_template.strip("/ ") else []
        name = render_template(self.config.filename_template, fields)[-1]
        dest = safe_join(Path(root or self.config.download_dir).expanduser(), *folder)
        return dest, name

    @staticmethod
    def _expected_bytes(selections: dict[int, Selection]) -> int:
        return sum(f.filesize for s in selections.values() for f in (s.video, s.audio) if f and f.filesize)

    def _check_storage(self, dest: Path, selections: dict[int, Selection]) -> None:
        total = self._expected_bytes(selections)
        probe = dest
        while not probe.exists():
            probe = probe.parent
        free = shutil.disk_usage(probe).free
        if total and total * 1.1 > free:
            raise EngineError(f"Not enough free space: need ~{total / 1e6:.0f} MB, {free / 1e6:.0f} MB free.")

    def download(self, post: PostInfo, prefs: Preferences, progress=None, root: str | None = None) -> DownloadResult:
        """`root`: the folder chosen when the download was added (default: the current setting)."""
        selections, notes = self.plan(post, prefs)
        dest, base = self._paths(post, root)
        try:
            dest.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            raise EngineError(f"O3in can't save to {dest}: {e.strerror or e}. Choose another folder.") from e
        self._check_storage(dest, selections)
        if progress:  # the size of everything chosen, so progress covers the whole download
            progress({"status": "planned", "expected_bytes": self._expected_bytes(selections) or None})

        complete = prefs.mode == Mode.COMPLETE_POST
        has_images = any(i.kind == "image" and prefs.wants(i.index) for i in post.items)
        want_images = has_images and prefs.mode in (Mode.IMAGES_ONLY, Mode.COMPLETE_POST, Mode.ORIGINAL, Mode.CUSTOM)
        req = DownloadRequest(
            post=post, selections=selections, dest_dir=dest, basename=base,
            write_subtitles=complete or (self.config.write_subtitles and bool(selections) and prefs.mode != Mode.AUDIO_ONLY),
            write_thumbnail=complete or self.config.write_thumbnail,
            items=self._chosen_files(post, prefs, selections),
            container_chosen=bool(prefs.container),
        )
        files: list[Path] = []
        adapter = self.adapters[post.adapter]
        if selections:
            files += adapter.download(req, progress)
        if want_images and (not selections or post.adapter == "gallery-dl"):
            files += self._download_images(post, req, progress)

        files = self._verify(files)
        for s in selections.values():
            notes += s.notes
        if complete or self.config.write_metadata:
            files.append(write_post_metadata(post, files, dest / f"{base}.o3in.json", selections))

        return DownloadResult(post, files, notes)

    @staticmethod
    def _chosen_files(post: PostInfo, prefs: Preferences, selections: dict[int, Selection]) -> list[int] | None:
        """Indexes of the files to fetch, or None for all. Only narrowed when the person chose
        items, so ordinary downloads stay exactly as before."""
        if prefs.items is None:
            return None
        return [i.index for i in post.items if i.index in selections
                or (i.kind == "image" and prefs.wants(i.index) and prefs.mode != Mode.VIDEO_ONLY)]

    def _download_images(self, post: PostInfo, req: DownloadRequest, progress) -> list[Path]:
        if post.adapter == "gallery-dl":
            return self.adapters["gallery-dl"].download(req, progress)
        gdl = self.adapters["gallery-dl"]
        if gdl.available():
            try:
                return gdl.download(req, progress)
            except AdapterError:
                pass
        return []

    @staticmethod
    def _verify(files: list[Path]) -> list[Path]:
        good = []
        for f in files:
            if not f.exists() or f.stat().st_size == 0:
                f.unlink(missing_ok=True)
                raise EngineError(f"Integrity check failed: {f.name} is missing or empty.")
            good.append(f)
        return good
