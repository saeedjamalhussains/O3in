"""URL validation and source-platform detection."""

from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit

# Host suffix -> platform id. Order matters only for readability.
PLATFORM_HOSTS: dict[str, tuple[str, ...]] = {
    "youtube": ("youtube.com", "youtu.be", "youtube-nocookie.com"),
    "instagram": ("instagram.com",),
    "facebook": ("facebook.com", "fb.watch", "fb.com"),
    "x": ("x.com", "twitter.com"),
    "pinterest": ("pinterest.com", "pin.it") + tuple(
        f"pinterest.{tld}" for tld in ("co.uk", "ca", "de", "fr", "es", "it", "jp", "com.au", "com.mx", "ch", "at", "nz", "pt", "se", "dk", "ie", "ru", "cl", "co.kr", "ph")
    ),
    "threads": ("threads.net", "threads.com"),
    "reddit": ("reddit.com", "redd.it", "redditmedia.com"),
}

MAX_URL_LENGTH = 2048
_URL_IN_TEXT = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)


class InvalidURL(ValueError):
    pass


class LoginRequired(InvalidURL):
    """The link points to something that is never a downloadable post (messages, settings)."""


# Paths that can be downloaded, but only with the user's own sign-in (stories etc.).
SIGNIN_ONLY_PATHS: dict[str, tuple[tuple[str, str], ...]] = {
    "instagram": (("/stories/", "Instagram stories"), ("/s/", "Instagram story highlights")),
    "facebook": (("/stories/", "Facebook stories"),),
}

# Paths that are never media posts, signed in or not.
NOT_A_POST_PATHS: dict[str, tuple[tuple[str, str], ...]] = {
    "instagram": (("/direct/", "Instagram messages"), ("/accounts/", "Instagram account settings")),
    "facebook": (("/messages/", "Facebook messages"),),
    "x": (("/messages", "X messages"), ("/i/bookmarks", "X bookmarks")),
    "youtube": (("/feed/", "YouTube account feeds"),),
    "reddit": (("/message/", "Reddit messages"), ("/settings", "Reddit settings")),
}


def _match(table: dict, platform: str, path: str) -> str | None:
    path = (path or "/").lower()
    for prefix, what in table.get(platform, ()):
        if path.startswith(prefix):
            return what
    return None


def signin_only_reason(platform: str, url: str) -> str | None:
    """What kind of content this is, if it is only ever visible when signed in."""
    return _match(SIGNIN_ONLY_PATHS, platform, urlsplit(url).path)


@dataclass(frozen=True)
class SourceURL:
    url: str
    platform: str  # one of PLATFORM_HOSTS keys, or "generic"
    host: str


def _host_matches(host: str, suffix: str) -> bool:
    return host == suffix or host.endswith("." + suffix)


def detect_platform(host: str) -> str:
    host = host.lower().rstrip(".")
    for platform, suffixes in PLATFORM_HOSTS.items():
        if any(_host_matches(host, s) for s in suffixes):
            return platform
    return "generic"


def validate(raw: str, allow_generic: bool = False) -> SourceURL:
    """Validate a user-supplied URL. Rejects non-http(s), credentials in URLs,
    local/private addresses and (by default) unsupported hosts."""
    if not isinstance(raw, str):
        raise InvalidURL("URL must be text")
    url = raw.strip()
    if not url:
        raise InvalidURL("URL is empty")
    if len(url) > MAX_URL_LENGTH:
        raise InvalidURL("URL is too long")
    if "://" not in url:
        url = "https://" + url
    parts = urlsplit(url)
    if parts.scheme.lower() not in ("http", "https"):
        raise InvalidURL(f"Unsupported scheme: {parts.scheme}")
    if parts.username or parts.password:
        raise InvalidURL("URLs containing credentials are not accepted")
    host = (parts.hostname or "").lower()
    if not host:
        raise InvalidURL("URL has no host")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip is not None or host == "localhost" or host.endswith(".localhost"):
        if ip is None or ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            raise InvalidURL("Local and private network addresses are not accepted")
    platform = detect_platform(host)
    if platform == "generic" and not allow_generic:
        raise InvalidURL(f"Unsupported platform: {host}")
    if what := _match(NOT_A_POST_PATHS, platform, parts.path):
        raise LoginRequired(f"{what} aren't posts, so there's nothing to download. Paste a link to a post, reel, story or video.")
    normalized = urlunsplit(("https", parts.netloc.lower(), parts.path or "/", parts.query, ""))
    return SourceURL(url=normalized, platform=platform, host=host)


def extract_urls(text: str) -> list[str]:
    """Pull every http(s) URL out of free text (batch paste, share sheets)."""
    seen: list[str] = []
    for m in _URL_IN_TEXT.finditer(text or ""):
        u = m.group(0).rstrip(").,;]")
        if u not in seen:
            seen.append(u)
    return seen
