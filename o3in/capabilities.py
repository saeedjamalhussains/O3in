"""What a specific post can offer, so interfaces only show real choices."""

from __future__ import annotations

from .adapters.base import PostInfo
from .adapters.gallerydl import served_container
from .quality import (DYNAMIC_RANGE_RANK, ContainerIncompatible, MediaFormat, Mode, Preferences,
                      QualityUnavailable, codec_family, compatible_containers, select)

PLATFORM_NAMES = {"youtube": "YouTube", "instagram": "Instagram", "facebook": "Facebook",
                  "x": "X", "pinterest": "Pinterest", "threads": "Threads", "reddit": "Reddit", "generic": "Web"}


def _uniq_sorted(values, key=None, reverse=True):
    return sorted({v for v in values if v is not None}, key=key, reverse=reverse)


def capabilities(post: PostInfo) -> dict:
    fmts: list[MediaFormat] = [f for i in post.items for f in i.formats]
    videos = [f for f in fmts if f.has_video]
    audios = [f for f in fmts if f.has_audio]
    has_images = any(i.kind == "image" for i in post.items)
    has_video, has_audio = bool(videos), bool(audios)

    heights = _uniq_sorted(f.resolution for f in videos)
    ranges = _uniq_sorted(((f.dynamic_range or "SDR").upper() for f in videos),
                          key=lambda r: DYNAMIC_RANGE_RANK.get(r, 0))
    fps = _uniq_sorted(round(f.fps) for f in videos if f.fps)
    vcodecs = _uniq_sorted((codec_family(f.vcodec) for f in videos if codec_family(f.vcodec) != "unknown"), reverse=False)
    acodecs = _uniq_sorted((codec_family(f.acodec) for f in audios if codec_family(f.acodec) != "unknown"), reverse=False)
    containers: list[str] = []
    one_per_codec = list({codec_family(a.acodec): a for a in audios if not a.has_video}.values()) or [None]
    for v in videos:
        for a in ([None] if v.has_audio else one_per_codec):
            for c in compatible_containers(v, a):
                if c not in containers:
                    containers.append(c)
    order = ["mp4", "webm", "mkv"]
    containers.sort(key=lambda c: order.index(c) if c in order else 9)

    if has_video and has_images:
        kind = "mixed"
    elif has_video:
        kind = "carousel" if len(post.items) > 1 else "video"
    elif has_images:
        kind = "gallery" if len(post.items) > 1 else "image"
    else:
        kind = "audio"

    if post.adapter == "gallery-dl":
        # gallery-dl saves each file exactly as served, so there's nothing to pick between.
        served = {str(f.get("extension") or "").lower() for f in (post.raw.get("files") or []) if f.get("extension")}
        containers = sorted(served & {"mp4", "webm", "mkv", "mov"}) or containers
        modes = [Mode.ORIGINAL] + ([Mode.IMAGES_ONLY] if has_images and has_video else []) + [Mode.COMPLETE_POST]
        return _result(post, kind, has_video, has_audio, has_images, heights, ranges, fps, vcodecs, acodecs, containers, modes)

    modes = [Mode.ORIGINAL]
    if len(heights) > 1 or len(vcodecs) > 1 or len(ranges) > 1:
        modes.append(Mode.CUSTOM)
    if heights and heights[0] > 1080:
        modes.append(Mode.BALANCED)
    if len(heights) > 1:
        modes.append(Mode.DATA_SAVER)
    if has_video and has_audio:
        modes += [Mode.VIDEO_ONLY, Mode.AUDIO_ONLY]
    elif has_audio and not has_video:
        modes.append(Mode.AUDIO_ONLY)
    if has_images and (has_video or has_audio):
        modes.append(Mode.IMAGES_ONLY)
    modes.append(Mode.COMPLETE_POST)
    return _result(post, kind, has_video, has_audio, has_images, heights, ranges, fps, vcodecs, acodecs, containers, modes)


def _result(post, kind, has_video, has_audio, has_images, heights, ranges, fps, vcodecs, acodecs, containers, modes) -> dict:
    return {
        "platform": post.platform,
        "platform_name": PLATFORM_NAMES.get(post.platform, post.platform),
        "kind": kind,
        "item_count": len(post.items),
        "has_video": has_video, "has_audio": has_audio, "has_images": has_images,
        "has_subtitles": bool(post.subtitles), "subtitle_langs": sorted(post.subtitles)[:40],
        "heights": heights, "dynamic_ranges": ranges, "fps": fps,
        "vcodecs": vcodecs, "acodecs": acodecs, "containers": containers,
        "modes": [m.value for m in modes],
        "public_copy": bool(post.raw.get("o3in_anonymous")),  # signed in, but the public copy was used
    }


def selection_summary(post, prefs: Preferences) -> dict:
    """Per-item selection plus a total estimated size; errors are reported, never downgraded."""
    items, total, unknown = [], 0, False
    for item in post.items:
        if not prefs.wants(item.index):
            items.append({"index": item.index, "kind": item.kind, "included": False, "skipped": True})
            continue
        if not item.formats:
            items.append({"index": item.index, "kind": item.kind,
                          "included": prefs.mode in (Mode.ORIGINAL, Mode.CUSTOM, Mode.IMAGES_ONLY, Mode.COMPLETE_POST)})
            continue
        if prefs.mode == Mode.IMAGES_ONLY:
            items.append({"index": item.index, "kind": item.kind, "included": False})
            continue
        try:
            s = select(item.formats, prefs)
            if post.adapter == "gallery-dl":
                s.container = served_container(post, item.index) or s.container
        except (QualityUnavailable, ContainerIncompatible) as e:
            alt = getattr(e, "available", None) or getattr(e, "compatible", None) or []
            items.append({"index": item.index, "kind": item.kind, "error": str(e), "available": alt})
            continue
        for f in (s.video, s.audio):
            if f is not None:
                if f.filesize:
                    total += f.filesize
                else:
                    unknown = True
        items.append({"index": item.index, "kind": item.kind, "included": True, **s.to_dict()})
    return {"items": items, "estimated_bytes": total or None, "estimate_partial": unknown,
            "ok": not any("error" in i for i in items)}
