"""Complete Post archiving: structured metadata beside the untouched media."""

from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path

from . import __version__
from .adapters.base import PostInfo


def sha256(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(chunk):
            h.update(block)
    return h.hexdigest()


def hashtags(text: str | None) -> list[str]:
    if not text:
        return []
    out = []
    for word in text.split():
        if word.startswith("#") and len(word) > 1:
            tag = word[1:].rstrip(".,!?;:")
            if tag and tag not in out:
                out.append(tag)
    return out


def write_post_metadata(post: PostInfo, files: list[Path], dest: Path, selections: dict | None = None) -> Path:
    published = (datetime.fromtimestamp(post.timestamp, tz=timezone.utc).isoformat()
                 if post.timestamp else None)
    doc = {
        "o3in_version": __version__,
        "archived_at": datetime.fromtimestamp(time.time(), tz=timezone.utc).isoformat(),
        "source_url": post.url,
        "platform": post.platform,
        "post_id": post.id,
        "title": post.title,
        "creator": {"name": post.uploader, "url": post.uploader_url},
        "published_at": published,
        "description": post.description,
        "tags": post.tags,
        "hashtags": hashtags(post.description),
        "duration_seconds": post.duration,
        "extractor": post.adapter,
        "quality_note": ("Files are the highest representation the platform distributed, "
                         "which may differ from the creator's original master."),
        "selections": {str(k): v.to_dict() for k, v in (selections or {}).items()},
        "files": [
            {"name": p.name, "bytes": p.stat().st_size, "sha256": sha256(p)}
            for p in files if p.exists()
        ],
    }
    dest.write_text(json.dumps(doc, indent=2, ensure_ascii=False), "utf-8")
    return dest
