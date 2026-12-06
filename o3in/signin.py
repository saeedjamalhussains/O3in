"""Optional use of the person's own browser sign-in, per platform.

O3in never asks for, stores or sends a password. When a person turns sign-in on
for a platform, O3in reads that platform's session cookies from the browser
they already use, locally, and the extractors send them only to that platform.
Platforms without sign-in turned on stay fully anonymous.
"""

from __future__ import annotations

import importlib.util
import os
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

BROWSERS = {
    "chrome": "Chrome", "safari": "Safari", "firefox": "Firefox", "edge": "Edge",
    "brave": "Brave", "chromium": "Chromium", "opera": "Opera", "vivaldi": "Vivaldi",
}
_MAC_APPS = {
    "chrome": "Google Chrome.app", "safari": "Safari.app", "firefox": "Firefox.app",
    "edge": "Microsoft Edge.app", "brave": "Brave Browser.app",
    "chromium": "Chromium.app", "opera": "Opera.app", "vivaldi": "Vivaldi.app",
}

# Platforms where signing in can unlock more (stories, followers-only posts, age-gated videos).
PLATFORMS = {
    "instagram": ("Instagram", "https://www.instagram.com/", (".instagram.com",), ("sessionid",)),
    "facebook": ("Facebook", "https://www.facebook.com/", (".facebook.com",), ("c_user",)),
    "x": ("X", "https://x.com/", (".x.com", ".twitter.com"), ("auth_token",)),
    "threads": ("Threads", "https://www.threads.net/", (".threads.com", ".threads.net", ".instagram.com"), ("sessionid",)),
    "youtube": ("YouTube", "https://www.youtube.com/", (".youtube.com",), ("SAPISID", "__Secure-3PAPISID", "LOGIN_INFO")),
    "pinterest": ("Pinterest", "https://www.pinterest.com/", (".pinterest.com",), ("_pinterest_sess",)),
    "reddit": ("Reddit", "https://www.reddit.com/", (".reddit.com",), ("reddit_session",)),
}


def browser_name(b: str | None) -> str:
    if b == "app":
        return "O3in"
    return BROWSERS.get(b or "", b or "")


def platform_name(p: str) -> str:
    return PLATFORMS.get(p, (p,))[0]


def installed_browsers() -> list[str]:
    if sys.platform == "darwin":
        roots = [Path("/Applications"), Path.home() / "Applications"]
        return [b for b, app in _MAC_APPS.items() if any((r / app).exists() for r in roots)]
    return [b for b in BROWSERS if b != "safari"]


_BUNDLE_IDS = {  # macOS bundle id (lower-case) -> browser
    "com.google.chrome": "chrome", "com.apple.safari": "safari", "org.mozilla.firefox": "firefox",
    "com.microsoft.edgemac": "edge", "com.brave.browser": "brave", "org.chromium.chromium": "chromium",
    "com.operasoftware.opera": "opera", "com.vivaldi.vivaldi": "vivaldi",
}


def _mac_default() -> str | None:
    import plistlib
    plist = Path.home() / "Library/Preferences/com.apple.LaunchServices/com.apple.launchservices.secure.plist"
    try:
        handlers = plistlib.loads(plist.read_bytes()).get("LSHandlers", [])
    except Exception:
        return None
    for scheme in ("https", "http"):
        for h in handlers:
            if h.get("LSHandlerURLScheme") == scheme:
                return _BUNDLE_IDS.get(str(h.get("LSHandlerRoleAll", "")).lower())
    return "safari"  # macOS falls back to Safari when nothing else is set


def _windows_default() -> str | None:
    try:
        import winreg
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                             r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\https\UserChoice")
        prog = str(winreg.QueryValueEx(key, "ProgId")[0]).lower()
    except Exception:
        return None
    for needle, b in (("chrome", "chrome"), ("brave", "brave"), ("firefox", "firefox"), ("msedge", "edge"),
                      ("opera", "opera"), ("vivaldi", "vivaldi"), ("chromium", "chromium")):
        if needle in prog:
            return b
    return None


def _linux_default() -> str | None:
    import subprocess
    try:
        out = subprocess.run(["xdg-settings", "get", "default-web-browser"], capture_output=True, text=True, encoding="utf-8", errors="replace",
                             timeout=5).stdout.lower()
    except Exception:
        return None
    for needle, b in (("brave", "brave"), ("chromium", "chromium"), ("chrome", "chrome"), ("firefox", "firefox"),
                      ("edge", "edge"), ("opera", "opera"), ("vivaldi", "vivaldi")):
        if needle in out:
            return b
    return None


def default_browser() -> str | None:
    """The person's system default browser, if O3in can read sign-ins from it;
    otherwise the first supported browser installed."""
    detect = _mac_default if sys.platform == "darwin" else _windows_default if os.name == "nt" else _linux_default
    b = detect()
    installed = installed_browsers()
    if b in BROWSERS and (b in installed or sys.platform != "darwin"):
        return b
    return installed[0] if installed else None


# Sign-ins made inside the app itself (the Android app's sign-in page), as "app" in place of a
# browser name. Their cookies are handed in by the app and only kept in memory here.
APP = "app"
_APP_COOKIES: dict[str, list] = {}
_APP_FILES: dict[str, Path] = {}


def set_app_signin(platform: str, cookies: dict[str, str] | None, folder: Path | None = None) -> list:
    """Use these cookies ({domain: "name=value; ..."}) for `platform`; None signs out. Only the
    platform's own domains are kept. gallery-dl needs a cookies file: it goes in `folder` (the
    app's private work folder) and is deleted on sign-out. Returns the cookies kept."""
    import http.cookiejar
    old = _APP_FILES.pop(platform, None)
    if old:
        old.unlink(missing_ok=True)
    domains = PLATFORMS.get(platform, (None, None, ()))[2]
    jar = []
    for domain, header in (cookies or {}).items():
        d = domain if domain.startswith(".") else "." + domain.lstrip(".")
        if not _on_domains(d, domains):
            continue
        for part in (header or "").split(";"):
            name, eq, value = part.strip().partition("=")
            if eq and name:
                jar.append(http.cookiejar.Cookie(0, name, value, None, False, d, True, True, "/", True,
                                                 True, None, False, None, None, {}))
    if jar:
        _APP_COOKIES[platform] = jar
        if folder is not None:
            f = Path(folder) / f"signin-{platform}.txt"
            lines = ["# Netscape HTTP Cookie File"] + [
                f"{c.domain}\tTRUE\t/\tTRUE\t0\t{c.name}\t{c.value}" for c in jar]
            f.write_text("\n".join(lines) + "\n", "utf-8")
            f.chmod(0o600)
            _APP_FILES[platform] = f
    else:
        _APP_COOKIES.pop(platform, None)
    return jar


def app_signed_in(platform: str) -> bool:
    need = PLATFORMS.get(platform, (None, None, (), ()))[3]
    names = {c.name for c in _APP_COOKIES.get(platform, [])}
    return bool(names) and any(n in names for n in need)


def gallerydl_args(browser: str, platform: str | None = None) -> list[str]:
    """Only the platform's own cookies are read (gallery-dl filters them in the browser's database)."""
    if browser == APP:
        f = _APP_FILES.get(platform or "")
        return ["--cookies", str(f)] if f else []
    domains = PLATFORMS.get(platform or "", (None, None, ()))[2]
    return ["--cookies-from-browser", f"{browser}/{domains[0]}" if domains else browser]


def _on_domains(cookie_domain: str, domains) -> bool:
    d = cookie_domain if cookie_domain.startswith(".") else "." + cookie_domain
    return any(d.endswith(x) for x in domains)


class _Quiet:
    def debug(self, *a, **k): pass
    info = warning = debug
    def error(self, *a, **k): pass


_CACHE: dict[tuple[str, str], tuple[float, list]] = {}
_CACHE_LOCK = threading.Lock()
CACHE_SECONDS = 10 * 60


def forget_cookies() -> None:
    """Drop every cookie held in memory (called when sign-ins change and on exit)."""
    with _CACHE_LOCK:
        _CACHE.clear()


def platform_cookies(platform: str, browser: str) -> list:
    """The browser's cookies for this platform's domains only. Kept in memory (never on disk)
    for a few minutes, so the browser's cookie store isn't decrypted for every request."""
    if browser == APP:
        return list(_APP_COOKIES.get(platform, []))
    key = (platform, browser)
    with _CACHE_LOCK:
        hit = _CACHE.get(key)
        if hit and time.monotonic() - hit[0] < CACHE_SECONDS:
            return hit[1]
    from yt_dlp.cookies import extract_cookies_from_browser
    domains = PLATFORMS.get(platform, (None, None, ()))[2]
    jar = extract_cookies_from_browser(browser, None, logger=_Quiet())
    cookies = [c for c in jar if domains and _on_domains(c.domain, domains)]
    with _CACHE_LOCK:
        _CACHE[key] = (time.monotonic(), cookies)
    return cookies


@dataclass
class SigninCheck:
    status: str  # "ok" | "not_signed_in" | "error"
    message: str
    detail: str | None = None
    fix: str | None = None  # "full_disk_access": the interface offers to open that setting

    def to_dict(self) -> dict:
        return {"status": self.status, "message": self.message, "detail": self.detail, "fix": self.fix}


# Where each browser keeps its data on macOS (used to tell "macOS blocked us" apart from other failures).
_MAC_DATA = {
    "chrome": "Library/Application Support/Google/Chrome",
    "brave": "Library/Application Support/BraveSoftware/Brave-Browser",
    "edge": "Library/Application Support/Microsoft Edge",
    "chromium": "Library/Application Support/Chromium",
    "opera": "Library/Application Support/com.operasoftware.Opera",
    "vivaldi": "Library/Application Support/Vivaldi",
    "firefox": "Library/Application Support/Firefox",
    "safari": "Library/Containers/com.apple.Safari/Data/Library/Cookies",
}
_HOST_APPS = {
    "com.apple.Terminal": "Terminal", "com.googlecode.iterm2": "iTerm", "com.anthropic.claudefordesktop": "Claude",
    "com.microsoft.VSCode": "Visual Studio Code", "dev.warp.Warp-Stable": "Warp", "com.mitchellh.ghostty": "Ghostty",
}


def host_app() -> str:
    """The macOS app that O3in is running inside; macOS grants data access to that app."""
    from . import runtime
    if runtime.frozen():
        return "O3in"
    bid = os.environ.get("__CFBundleIdentifier", "")
    if bid in _HOST_APPS:
        return _HOST_APPS[bid]
    term = os.environ.get("TERM_PROGRAM", "")
    return {"Apple_Terminal": "Terminal", "iTerm.app": "iTerm", "vscode": "Visual Studio Code",
            "WarpTerminal": "Warp", "claude-desktop": "Claude"}.get(term, "the app you run O3in from (e.g. Terminal)")


def macos_blocked(browser: str) -> bool:
    """True when macOS privacy protection stops this process reading the browser's data folder."""
    if sys.platform != "darwin" or browser not in _MAC_DATA:
        return False
    try:
        os.listdir(Path.home() / _MAC_DATA[browser])
    except PermissionError:
        return True
    except OSError:
        return False
    return False


def blocked_help(browser: str) -> str:
    app = host_app()
    if app == "O3in":
        return (f"macOS is blocking O3in from reading {browser_name(browser)}'s data. Open Full Disk Access, "
                "turn on O3in (use + to add it from Applications if it isn't listed), then quit and reopen O3in. "
                "If O3in is already on, select it, remove it with −, and add it again: macOS needs this after "
                "each O3in update.")
    return (f"macOS is blocking {app} (which is running O3in) from reading {browser_name(browser)}'s data. "
            f"To allow it, open System Settings → Privacy & Security → Full Disk Access, turn on {app}, "
            f"then quit and reopen {app} and start O3in again.")


# The settings pages O3in may open for the person (fixed addresses, nothing taken from a request).
SETTINGS_PAGES = {
    "full_disk_access": "x-apple.systempreferences:com.apple.preference.security?Privacy_AllFiles",
}


def open_settings(page: str) -> bool:
    """Open a macOS System Settings page, e.g. Full Disk Access, so the person can allow O3in."""
    url = SETTINGS_PAGES.get(page)
    if sys.platform != "darwin" or not url:
        return False
    import subprocess
    return subprocess.run(["open", url], capture_output=True, timeout=10).returncode == 0


def unreadable_help(browser: str) -> str:
    name = browser_name(browser)
    if macos_blocked(browser):
        return blocked_help(browser)
    if sys.platform == "darwin" and browser in ("chrome", "edge", "brave", "chromium", "opera", "vivaldi"):
        return (f"macOS should ask to let O3in use “{name} Safe Storage” in your keychain. Click Always Allow "
                "(or Allow), then try again. If you clicked Deny, just try again to get the prompt back.")
    if os.name == "nt" and browser in ("chrome", "edge", "brave", "chromium", "opera", "vivaldi"):
        return (f"On Windows, {name} locks its sign-ins so other apps can't read them. Log in to the site "
                "in Firefox instead and choose Firefox in O3in's Sign-ins.")
    if browser in ("chrome", "edge", "brave", "chromium", "opera", "vivaldi"):
        return f"Close {name} completely and try again; it can lock its cookie file while open."
    return f"Make sure {name} is installed and you have opened it at least once."


def check(platform: str, browser: str) -> SigninCheck:
    """Confirm the person is actually logged in to `platform` in `browser`, reading cookies locally."""
    pname, _, domains, session_names = PLATFORMS.get(platform, (platform, "", (), ()))
    bname = browser_name(browser)
    if browser not in BROWSERS:
        return SigninCheck("error", f"{browser} isn't a supported browser.")
    if importlib.util.find_spec("yt_dlp") is None:
        return SigninCheck("error", "yt-dlp is not installed, so sign-in can't be used.")

    if macos_blocked(browser):
        return SigninCheck("error", f"O3in couldn't read your {bname} sign-in. {blocked_help(browser)}",
                           detail=f"PermissionError: macOS denied access to ~/{_MAC_DATA[browser]}",
                           fix="full_disk_access")
    with _CACHE_LOCK:
        _CACHE.pop((platform, browser), None)  # a check always reads fresh
    try:
        jar = platform_cookies(platform, browser)
    except Exception as e:  # permission denied, keychain refused, missing profile...
        return SigninCheck("error", f"O3in couldn't read your {bname} sign-in. {unreadable_help(browser)}",
                           detail=f"{type(e).__name__}: {e}")
    for c in jar:
        if c.name in session_names and c.value:
            return SigninCheck("ok", f"Using your {pname} sign-in from {bname}.")
    return SigninCheck("not_signed_in",
                       f"You're not logged in to {pname} in {bname}. Open {pname} in {bname}, log in, then try again.")

