"""Platform adapter contract.

An adapter turns a validated URL into a normalised PostInfo, and downloads a
chosen selection. Adapters must never re-encode media and must never attempt
to bypass DRM, paywalls or private-account protections.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from ..quality import MediaFormat, Selection


class AdapterError(Exception):
    pass


ProgressFn = Callable[[dict], None]
BrowserFor = Callable[[str], "str | None"]  # platform -> browser to take sign-in from


@dataclass
class MediaItem:
    """One piece of media inside a post (a video, a carousel slide, an image pin)."""
    index: int
    kind: str  # "video" | "image" | "audio"
    formats: list[MediaFormat] = field(default_factory=list)
    image_url: str | None = None
    width: int | None = None
    height: int | None = None
    source_id: str | None = None

    def to_dict(self) -> dict:
        return {
            "index": self.index,
            "kind": self.kind,
            "formats": [f.to_dict() for f in self.formats],
            "image_url": self.image_url,
            "width": self.width,
            "height": self.height,
        }


@dataclass
class PostInfo:
    url: str
    platform: str
    id: str
    title: str | None = None
    uploader: str | None = None
    uploader_url: str | None = None
    timestamp: int | None = None
    description: str | None = None
    tags: list[str] = field(default_factory=list)
    duration: float | None = None
    thumbnails: list[str] = field(default_factory=list)
    subtitles: dict[str, list[str]] = field(default_factory=dict)  # lang -> exts
    items: list[MediaItem] = field(default_factory=list)
    adapter: str = ""
    raw: dict = field(default_factory=dict, repr=False)

    def to_dict(self, include_raw: bool = False) -> dict:
        d = {
            "url": self.url, "platform": self.platform, "id": self.id, "title": self.title,
            "uploader": self.uploader, "uploader_url": self.uploader_url,
            "timestamp": self.timestamp, "description": self.description, "tags": self.tags,
            "duration": self.duration, "thumbnails": self.thumbnails, "subtitles": self.subtitles,
            "items": [i.to_dict() for i in self.items], "adapter": self.adapter,
        }
        if include_raw:
            d["raw"] = self.raw
        return d


@dataclass
class DownloadRequest:
    post: PostInfo
    selections: dict[int, Selection]  # item index -> selection (video/audio items)
    dest_dir: Path
    basename: str
    write_subtitles: bool = False
    write_thumbnail: bool = False
    include_images: bool = True
    items: list[int] | None = None  # 0-based indexes to save; None = every item
    container_chosen: bool = False  # the person picked the file type: keep it exactly


class Adapter(ABC):
    name: str = "base"

    @abstractmethod
    def available(self) -> bool:
        """Whether the backing tool is installed."""

    @abstractmethod
    def analyse(self, url: str, platform: str) -> PostInfo: ...

    @abstractmethod
    def download(self, req: DownloadRequest, progress: ProgressFn | None = None) -> list[Path]: ...
