"""The bridge between the Android app (Kotlin) and O3in's engine.

The app calls these functions through Chaquopy; everything crosses as JSON text. Nothing is
remembered: no history and no caches. Sign-ins are made on the site's own page inside the app;
the app hands their cookies in (see set_signin) and they are only held in memory here. Downloads in progress live in the app's private
work folder, and the app moves each finished file to the folder the person chose.

On Android every download is one MP4 and the only choice is the quality (a resolution, or the
best there is). Photos in a post are saved as they are.
"""

from __future__ import annotations

import itertools
import json
import re
import shutil
import threading
from pathlib import Path

from . import __version__, merge, quality, signin, urls
from .capabilities import PLATFORM_NAMES, selection_summary
from .config import Config
from .engine import Engine, EngineError
from .quality import RESOLUTION_LABELS, Mode, Preferences, joinable
from .queue import DownloadQueue

# What to say when a post needs a sign-in. On the phone, sign-ins are made inside O3in.
_NOT_PUBLIC = {
    "login_required": "Only people signed in can see this.",
    "private": "This account is private. If you follow it, sign in to see it.",
    "not_public": "This post isn't public.",
    "age_restricted": "This video is age-restricted.",
    "signin_failed": "The sign-in didn't work.",
}


def _explain(reason: str | None, platform: str | None, signed_in: bool) -> str | None:
    if reason not in _NOT_PUBLIC:
        return None
    name = signin.platform_name(platform or "") or "the site"
    if signed_in:
        return f"{_NOT_PUBLIC[reason]} Your {name} account can't see it either, or the sign-in has expired: sign in again in Sign-ins."
    return f"{_NOT_PUBLIC[reason]} Sign in to {name} in Sign-ins to save it."

_lock = threading.Lock()
_state: dict = {}
_posts: dict[str, object] = {}  # the last few posts looked at, in memory only
_KEEP_POSTS = 8


def start(work_dir: str, muxer) -> str:
    """Called once when the app starts. `muxer` is Android's MediaMuxer wrapper (see merge.MUXER)."""
    with _lock:
        if "queue" not in _state:
            merge.MUXER = muxer
            quality.limit_containers(quality.ANDROID_CONTAINERS)
            work = Path(work_dir)
            shutil.rmtree(work, ignore_errors=True)  # leftovers from a download the system stopped
            work.mkdir(parents=True, exist_ok=True)
            config = Config(download_dir=str(work), folder_template="", write_metadata=False,
                            write_subtitles=False, write_thumbnail=False, concurrency=2, signin={},
                            check_updates=False)
            engine = Engine(config)
            _state.update(work=work, engine=engine, queue=DownloadQueue(engine), ids=itertools.count(1))
    return __version__


def links(text: str) -> str:
    """The supported links in pasted or shared text, in order, without repeats."""
    return json.dumps(urls.extract_urls(text or ""))


def _signed_in(platform: str | None) -> bool:
    return bool(platform) and platform in _state["engine"].config.signin


def _error(e: EngineError) -> dict:
    d = e.to_dict()
    d["error"] = _explain(e.reason, e.platform, _signed_in(e.platform)) or d["error"]
    d["needs_signin"] = e.reason in _NOT_PUBLIC and e.platform in signin.PLATFORMS
    for k in ("browser", "browser_name", "signin_hint"):
        d.pop(k, None)
    return d


def _qualities(post) -> list[dict]:
    """The resolutions this post has as MP4 video, best first, each with its size when known."""
    heights = sorted({f.resolution for i in post.items for f in i.formats
                      if f.has_video and f.resolution and joinable(f)}, reverse=True)
    out = []
    for h in [0, *heights]:  # 0 = the best there is
        size = _size(post, selection_summary(post, _prefs(h)))
        name = "Best" if h == 0 else RESOLUTION_LABELS.get(h, f"{h}p")
        out.append({"height": h, "label": name, "bytes": size})
    if len(out) == 2:  # only one resolution: "Best" says it all
        out = out[:1]
        out[0]["label"] = f"Best · {heights[0]}p"
    return out


def _size(post, summary: dict) -> int | None:
    """The download's size. Where the site doesn't say, estimate it from the bitrate and length."""
    if not summary.get("estimate_partial"):
        return summary.get("estimated_bytes")
    durations = {i.index: getattr(i, "duration", None) or post.duration for i in post.items}
    total = 0
    for item in summary.get("items", []):
        for f in (item.get("video"), item.get("audio")):
            if not f:
                continue
            if f.get("filesize"):
                total += f["filesize"]
            elif f.get("tbr") and durations.get(item["index"]):
                total += int(f["tbr"] * 125 * durations[item["index"]])
            else:
                return None  # can't tell: say nothing rather than a wrong size
    return total or None


def analyse(url: str) -> str:
    """What the post holds and the qualities it offers as MP4."""
    try:
        post = _state["engine"].analyse(url)
    except EngineError as e:
        return json.dumps(_error(e))
    except Exception as e:  # a tool failure: report it, never crash the app
        return json.dumps({"error": f"O3in couldn't read this link: {e}", "reason": "error"})
    with _lock:
        _posts.pop(url, None)
        _posts[url] = post
        while len(_posts) > _KEEP_POSTS:
            _posts.pop(next(iter(_posts)))
    kinds = [i.kind for i in post.items]
    return json.dumps({
        "title": post.title or post.id, "uploader": post.uploader, "duration": post.duration,
        "platform": PLATFORM_NAMES.get(post.platform, post.platform),
        "thumbnails": _thumbs(post.thumbnails),
        "videos": kinds.count("video"), "images": kinds.count("image"), "items": len(kinds),
        "qualities": _qualities(post) if "video" in kinds else [],
    }, default=str)


def _thumbs(urls: list[str]) -> list[str]:
    """Pictures to try in order. YouTube's largest one is missing on older videos."""
    out = list(urls or [])
    for u in urls or []:
        m = re.match(r"https://i\.ytimg\.com/vi(?:_webp)?/([\w-]+)/", u)
        if m:
            out.append(f"https://i.ytimg.com/vi/{m.group(1)}/hqdefault.jpg")
    return list(dict.fromkeys(out))


def _prefs(height: int) -> Preferences:
    return Preferences(mode=Mode.ORIGINAL, max_height=int(height) or None)


def add(url: str, height: int = 0) -> int:
    """Start a download at this quality (0 = best). Each gets its own work folder, so its files
    are easy to hand over."""
    q: DownloadQueue = _state["queue"]
    folder = _state["work"] / f"job-{next(_state['ids'])}"
    folder.mkdir(parents=True, exist_ok=True)
    job = q.add(url, _prefs(height), post=_posts.get(url), folder=str(folder))
    return job.id


def jobs() -> str:
    """Every download still in the queue. Saved ones leave it a few seconds after finishing."""
    out = []
    for j in _state["queue"].jobs():
        d = j.to_dict()
        d["error"] = _explain(j.reason, j.platform, _signed_in(j.platform)) or d["error"]
        out.append(d)
    return json.dumps(out, default=str)


def cancel(job_id: int) -> bool:
    return _state["queue"].cancel(int(job_id))


# Each site's own sign-in form (the home page often only offers "Open app").
_LOGIN = {
    "instagram": "https://www.instagram.com/accounts/login/",
    "facebook": "https://m.facebook.com/login/",
    "x": "https://x.com/i/flow/login",
    "threads": "https://www.threads.com/login",
    "youtube": "https://accounts.google.com/ServiceLogin?service=youtube&continue=https://www.youtube.com/",
    "pinterest": "https://www.pinterest.com/login/",
    "reddit": "https://www.reddit.com/login/",
}


def platforms() -> str:
    """The sites you can sign in to, with their sign-in page and whether you're signed in."""
    return json.dumps([{"id": pid, "name": name, "home": _LOGIN.get(pid, home), "domains": [d.lstrip(".") for d in domains],
                        "signed_in": _signed_in(pid)}
                       for pid, (name, home, domains, _need) in signin.PLATFORMS.items()])


def set_signin(platform: str, cookies_json: str | None) -> str:
    """The app's sign-in page for `platform` finished (cookies_json: {domain: cookie header}), or
    the person signed out (None). Only this site's cookies are kept, in memory."""
    cookies = json.loads(cookies_json) if cookies_json else None
    signin.set_app_signin(platform, cookies, _state["work"])
    config = _state["engine"].config
    if cookies and signin.app_signed_in(platform):
        config.signin = {**config.signin, platform: signin.APP}
        return json.dumps({"ok": True})
    config.signin = {k: v for k, v in config.signin.items() if k != platform}
    signin.set_app_signin(platform, None)
    if cookies:
        return json.dumps({"ok": False, "error": f"You're not signed in to {signin.platform_name(platform)} yet."})
    return json.dumps({"ok": True})


def forget(job_id: int) -> bool:
    """Take an ended download (for example a failed one) off the list."""
    return _state["queue"].forget(int(job_id))


def pause(paused: bool) -> None:
    (_state["queue"].pause if paused else _state["queue"].resume)()


def release(folder: str) -> None:
    """The app has moved a finished download's files out: delete what's left of its work folder."""
    work: Path = _state["work"]
    target = Path(folder).resolve()
    if target != work.resolve() and work.resolve() in target.parents:
        shutil.rmtree(target, ignore_errors=True)
