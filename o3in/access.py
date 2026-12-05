"""Turn extractor failures into clear messages and next steps.

Without sign-in, O3in is anonymous, so anything a platform only shows to
logged-in users (stories, followers-only posts, age-gated videos) fails. The
messages here tell people how to use their own browser sign-in for that
platform, or what to fix when the sign-in they chose can't be read or used.
"""

from __future__ import annotations

import re

_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]|\[[0-9;]*m")

# Most specific first. Each: (reason, patterns)
_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    # The browser's cookies couldn't be read (macOS keychain/Full Disk Access, locked DB, missing profile).
    ("signin_failed", ("cookies database", "binarycookies", "failed to decrypt", "keyring", "keychain",
                       "operation not permitted", "unsupported browser", "could not copy chrome cookie",
                       "cookie database", "could not find firefox", "could not find chrome", "could not find edge",
                       "could not find brave", "could not find safari")),
    # Platforms that answer anonymous requests identically for private, login-only and deleted posts.
    ("not_public", ("empty media response", "accessible in your browser without being logged-in",
                    "requested content is not available, rate-limit reached or login required")),
    # YouTube's "Sign in to confirm you're not a bot": a temporary block, not a missing sign-in.
    ("rate_limited", ("not a bot",)),
    ("age_restricted", ("confirm your age", "age-restricted", "age restricted", "inappropriate for some users")),
    ("private", ("private account", "this account is private", "is private", "private video", "private post",
                 "only available to approved followers", "followers only")),
    ("login_required", ("log in", "login", "logged in", "sign in", "signed in", "--cookies", "cookies-from-browser",
                        "authentication", "authorization required", "members-only", "members only", "join this channel")),
    ("unavailable", ("404", "not found", "does not exist", "has been removed", "was removed", "no longer available",
                     "video unavailable", "content isn't available", "content is not available", "deleted",
                     "no downloadable media")),
    ("rate_limited", ("429", "rate-limit", "rate limit", "too many requests", "temporarily blocked")),
    ("drm", ("drm",)),
)

# Shown to the user. Everything else about the failure stays in `detail`.
MESSAGES = {
    "login_required": "This is only visible when you're signed in.",
    "private": "This post is from a private account.",
    "age_restricted": "This video is age-restricted, so it needs a signed-in account.",
    "not_public": "This post isn't visible without signing in. It may be from a private account, need a login, or have been deleted.",
    "signin_failed": "O3in couldn't read your browser sign-in.",
    "unavailable": "This post can't be found. It may have been deleted, or the link may be wrong.",
    "rate_limited": "The platform is limiting requests right now. Wait a few minutes and try again.",
    "drm": "This content is protected by DRM, which O3in never bypasses.",
    "unsupported": "O3in couldn't find any downloadable media in this post.",
    "missing_tool": "A required component is missing. Run 'o3in doctor' to see what to install.",
}

# Reasons another extractor with the same access can't fix, so stop trying.
NOT_PUBLIC = {"login_required", "private", "age_restricted", "drm", "not_public", "signin_failed"}
# Reasons that signing in (or fixing the sign-in) can solve.
NEEDS_SIGNIN = {"login_required", "private", "age_restricted", "not_public"}
_PRIORITY = ["signin_failed", "private", "age_restricted", "login_required", "not_public", "drm", "unavailable", "rate_limited",
             "missing_tool", "unsupported"]


def clean(text: str) -> str:
    """Strip terminal colour codes and tool prefixes from an error message."""
    text = _ANSI.sub("", str(text or ""))
    text = re.sub(r"^\s*(ERROR|WARNING):\s*", "", text, flags=re.I)
    return re.sub(r"\s+", " ", text).strip()


def classify(text: str) -> str:
    t = clean(text).lower()
    if "not installed" in t:
        return "missing_tool"
    for reason, patterns in _RULES:
        if any(p in t for p in patterns):
            return reason
    return "unsupported"


def most_relevant(reasons: list[str]) -> str:
    return min(reasons, key=lambda r: _PRIORITY.index(r) if r in _PRIORITY else len(_PRIORITY)) if reasons else "unsupported"


def message(reason: str, platform_name: str | None = None, browser_name: str | None = None) -> str:
    """User-facing message, aware of whether sign-in is already being used."""
    base = MESSAGES.get(reason, MESSAGES["unsupported"])
    if reason not in NEEDS_SIGNIN or not platform_name:
        return base
    if not browser_name:
        return f"{base} Log in to {platform_name} in your browser, then let O3in use that sign-in."
    if reason == "private":
        return (f"{base} O3in used your {platform_name} sign-in from {browser_name}, but that account can't see it. "
                f"You can only download private posts from accounts you follow.")
    return (f"{base} O3in used your {platform_name} sign-in from {browser_name}, but it didn't work. "
            f"Check you're still logged in to {platform_name} in {browser_name}, or that your account can see this post.")
