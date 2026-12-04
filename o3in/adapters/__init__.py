"""Adapter registry: which extractors to try, in order, for each platform."""

from __future__ import annotations

from .base import Adapter, AdapterError, DownloadRequest, MediaItem, PostInfo
from .gallerydl import GalleryDlAdapter
from .ytdlp import YtDlpAdapter

# Platform -> ordered adapter names. The first that succeeds wins; the next
# is tried when the first finds no media (e.g. image-only Instagram posts).
ROUTES: dict[str, tuple[str, ...]] = {
    "youtube": ("yt-dlp",),
    "instagram": ("yt-dlp", "gallery-dl"),
    "facebook": ("yt-dlp",),
    "x": ("yt-dlp", "gallery-dl"),
    "threads": ("yt-dlp", "gallery-dl"),
    "pinterest": ("gallery-dl", "yt-dlp"),
    "reddit": ("yt-dlp", "gallery-dl"),  # videos via yt-dlp; image posts and galleries via gallery-dl
    "generic": ("yt-dlp", "gallery-dl"),
}


def build_adapters(browser_for=None) -> dict[str, Adapter]:
    """Adapters are anonymous unless `browser_for(platform)` names a browser whose
    sign-in the person turned on for that platform."""
    return {"yt-dlp": YtDlpAdapter(browser_for), "gallery-dl": GalleryDlAdapter(browser_for)}


__all__ = ["Adapter", "AdapterError", "DownloadRequest", "MediaItem", "PostInfo", "ROUTES", "build_adapters"]
