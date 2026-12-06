"""Local web interface (stdlib only). Binds to loopback by default."""

from __future__ import annotations

import gzip
import hmac
import json
import os
import secrets
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path
from urllib.parse import urlsplit

from .. import __version__, runtime, signin, urls
from ..update import Updater
from ..capabilities import PLATFORM_NAMES, capabilities
from ..adapters.gallerydl import served_container
from ..config import SORT_BY_SITE, Config
from ..engine import Engine, EngineError
from ..quality import ContainerIncompatible, Mode, Preferences, QualityUnavailable, select
from ..queue import DownloadQueue

MAX_BODY = 1 << 20
CACHE_SECONDS = 15 * 60


CACHE_MAX = 32  # analysed posts can be large (YouTube lists hundreds of formats)
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), interest-cohort=()",
    "Content-Security-Policy": ("default-src 'none'; img-src https: data:; style-src 'unsafe-inline'; "
                                "script-src 'unsafe-inline'; connect-src 'self'; base-uri 'none'; "
                                "form-action 'none'; frame-ancestors 'none'"),
}


class PostCache:
    """Analysed posts keyed by normalised URL, so previews, option changes and
    the final download don't hit the platform repeatedly. Small, in memory, and
    least-recently-used entries go first."""

    def __init__(self, max_items: int = CACHE_MAX):
        self._d: dict[str, tuple[float, object]] = {}
        self._max = max_items
        self._lock = threading.Lock()

    def get(self, url: str):
        with self._lock:
            hit = self._d.pop(url, None)
            if hit and time.monotonic() - hit[0] < CACHE_SECONDS:
                self._d[url] = hit  # most recently used goes last
                return hit[1]
            return None

    def put(self, url: str, post) -> None:
        with self._lock:
            self._d.pop(url, None)
            self._d[url] = (time.monotonic(), post)
            while len(self._d) > self._max:
                self._d.pop(next(iter(self._d)))

    def clear(self) -> None:
        with self._lock:
            self._d.clear()


def check_links(text_or_list) -> list[dict]:
    raw = text_or_list if isinstance(text_or_list, list) else (urls.extract_urls(text_or_list) or
                                                                 [l for l in str(text_or_list).split() if l])
    out = []
    for r in raw[:500]:
        try:
            s = urls.validate(r)
            out.append({"input": r, "ok": True, "url": s.url, "platform": s.platform,
                        "platform_name": PLATFORM_NAMES.get(s.platform, s.platform)})
        except urls.InvalidURL as e:
            out.append({"input": r, "ok": False, "error": str(e)})
    return out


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


def native_look() -> str:
    """Which system's look the interface takes: mac, win or linux (GNOME style)."""
    return "mac" if sys.platform == "darwin" else "win" if os.name == "nt" else "linux"


def show_path(p: str | Path) -> str:
    """A folder as people read it: ~/Downloads rather than /Users/name/Downloads."""
    p = Path(p).expanduser()
    try:
        return str(Path("~") / p.relative_to(Path.home())) if p != Path.home() else "~"
    except ValueError:
        return str(p)


def use_folder(config: Config, folder: str) -> str:
    """Check and save the folder downloads go to. Raises ValueError with words for the person."""
    p = Path(str(folder or "").strip()).expanduser()
    if not str(folder or "").strip() or not p.is_absolute():
        raise ValueError("Choose a full folder path, for example ~/Downloads.")
    try:
        p.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise ValueError(f"O3in can't use {show_path(p)}: {e.strerror or e}.") from None
    if not p.is_dir() or not os.access(p, os.W_OK):
        raise ValueError(f"O3in can't save files in {show_path(p)}. Choose another folder.")
    config.download_dir = str(p.resolve())
    config.save()
    return config.download_dir


def reveal(path: str | Path) -> None:
    """Show a saved file in the system's file manager (Finder, Explorer, or the Linux file manager)."""
    p = Path(path)
    if not p.exists():
        raise ValueError("That file isn't there any more.")
    kw: dict = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if sys.platform == "darwin":
        cmd = ["open", "-R", str(p)]
    elif os.name == "nt":
        cmd = ["explorer", f"/select,{p}"]
    else:
        env = dict(os.environ)
        runtime.use_system_libraries(env)  # the file manager must not load the app's bundled libraries
        cmd, kw["env"] = ["xdg-open", str(p.parent)], env
    subprocess.Popen(cmd, **kw)


def make_handler(engine: Engine, queue: DownloadQueue, allowed_hosts: set[str], token: str | None = None,
                 updater: Updater | None = None, hooks: dict | None = None):
    hooks = hooks if hooks is not None else {}  # filled by the desktop window: choose_folder
    # A fresh secret per run, embedded in the page: only the page O3in served can use the API,
    # not other websites or other local programs that guess the port.
    token = token or secrets.token_urlsafe(32)
    page = (resources.files(__package__).joinpath("index.html").read_bytes()
            .replace(b"__O3IN_TOKEN__", token.encode()).replace(b"__O3IN_OS__", native_look().encode()))
    page_gz = gzip.compress(page, 9, mtime=0)
    cache = PostCache()

    def analysed(url: str):
        src = urls.validate(url)
        post = cache.get(src.url)
        if post is None:
            post = engine.analyse(src.url)
            cache.put(src.url, post)
        return post

    def settings_state() -> dict:
        c = engine.config
        return {"download_dir": c.download_dir, "display": show_path(c.download_dir),
                "sort_by_site": bool(c.folder_template.strip("/ ")), "can_browse": "choose_folder" in hooks}

    def signin_state() -> dict:
        chosen = engine.config.signin or {}
        default = signin.default_browser()
        return {
            "default": {"id": default, "name": signin.browser_name(default)} if default else None,
            "browsers": [{"id": b, "name": signin.browser_name(b)} for b in signin.installed_browsers()],
            "platforms": [{"id": pid, "name": name, "url": home, "browser": chosen.get(pid),
                           "browser_name": signin.browser_name(chosen.get(pid)) or None}
                          for pid, (name, home, _d, _s) in signin.PLATFORMS.items()],
        }

    def set_signin(platform: str, browser: str | None) -> dict:
        if platform not in signin.PLATFORMS:
            raise ValueError("Sign-in isn't available for that platform")
        chosen = dict(engine.config.signin or {})
        if not browser:
            chosen.pop(platform, None)
            result = {"status": "off", "message": f"O3in no longer uses a {signin.platform_name(platform)} sign-in."}
        else:
            if browser not in signin.BROWSERS:
                raise ValueError("Unsupported browser")
            check = signin.check(platform, browser)
            result = check.to_dict()
            if check.status != "ok":
                return {"check": result, **signin_state()}
            chosen[platform] = browser
        engine.config.signin = chosen
        engine.config.save()
        cache.clear()  # what's visible may have changed
        signin.forget_cookies()
        return {"check": result, **signin_state()}

    class Handler(BaseHTTPRequestHandler):
        server_version = "O3in"
        timeout = 30  # browsers open idle pre-connections; don't wait on them forever

        def log_message(self, *a):  # no request logging
            pass

        def _guard(self, api: bool = True) -> bool:
            # Defend against DNS rebinding, cross-site requests and other local programs.
            if self.headers.get("Host", "") not in allowed_hosts:
                self._send(403, {"error": "bad host"}); return False
            origin = self.headers.get("Origin")
            if origin and urlsplit(origin).netloc not in allowed_hosts:
                self._send(403, {"error": "cross-origin request refused"}); return False
            if api and self.headers.get("Sec-Fetch-Site", "same-origin") not in ("same-origin", "none"):
                self._send(403, {"error": "cross-site request refused"}); return False
            if api and not hmac.compare_digest(self.headers.get("X-O3in-Token", ""), token):
                self._send(403, {"error": "Reload the O3in page and try again."}); return False
            if self.command == "POST" and not self.headers.get("Content-Type", "").startswith("application/json"):
                self._send(415, {"error": "expected JSON"}); return False
            return True

        def _send(self, code: int, obj=None, body: bytes | None = None, ctype="application/json",
                  encoding: str | None = None):
            data = body if body is not None else json.dumps(obj, default=str, separators=(",", ":")).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")  # nothing about your links lingers in caches
            if encoding:
                self.send_header("Content-Encoding", encoding)
                self.send_header("Vary", "Accept-Encoding")
            for k, v in SECURITY_HEADERS.items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(data)

        def _json(self) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                raise ValueError("request too large")
            return json.loads(self.rfile.read(n) or b"{}")

        def do_GET(self):
            u = urlsplit(self.path)
            if u.path == "/":
                if not self._guard(api=False):
                    return
                if "gzip" in self.headers.get("Accept-Encoding", ""):
                    return self._send(200, body=page_gz, ctype="text/html; charset=utf-8", encoding="gzip")
                return self._send(200, body=page, ctype="text/html; charset=utf-8")
            if not self._guard():
                return
            if u.path == "/api/signin":
                return self._send(200, signin_state())
            if u.path == "/api/settings":
                return self._send(200, settings_state())
            if u.path == "/api/update":
                return self._send(200, updater.snapshot() if updater else {"status": "idle"})
            if u.path == "/api/jobs":
                return self._send(200, {"paused": queue.paused, "jobs": [j.to_dict() for j in queue.jobs()]})
            self._send(404, {"error": "not found"})

        def do_POST(self):
            if not self._guard():
                return
            try:
                body = self._json()
                path = urlsplit(self.path).path
                if path == "/api/check":  # instant, offline validation
                    return self._send(200, {"links": check_links(body.get("text", ""))})
                if path == "/api/analyse":
                    post = analysed(body.get("url", ""))
                    prefs = Preferences.from_dict(body.get("prefs") or {})
                    return self._send(200, {"post": post.to_dict(), "capabilities": capabilities(post),
                                            "selection": selection_summary(post, prefs)})
                if path == "/api/select":  # recompute choice for new options, from cache
                    post = analysed(body.get("url", ""))
                    prefs = Preferences.from_dict(body.get("prefs") or {})
                    return self._send(200, selection_summary(post, prefs))
                if path == "/api/download":
                    links = [l["url"] for l in check_links(body.get("urls") or body.get("text", "")) if l["ok"]]
                    if not links:
                        raise ValueError("No supported links to download")
                    prefs = Preferences.from_dict(body.get("prefs") or {})
                    jobs = [queue.add(u, prefs, post=cache.get(u)).to_dict()
                            for u in links]
                    return self._send(200, {"jobs": jobs})
                if path == "/api/settings":
                    if "download_dir" in body:
                        use_folder(engine.config, body["download_dir"])
                    if "sort_by_site" in body:
                        engine.config.folder_template = SORT_BY_SITE if body["sort_by_site"] else ""
                        engine.config.save()
                    return self._send(200, settings_state())
                if path == "/api/choose-folder":  # the system's own folder picker (desktop window only)
                    choose = hooks.get("choose_folder")
                    picked = choose(engine.config.download_dir) if choose else None
                    if picked:
                        use_folder(engine.config, picked)
                    return self._send(200, {**settings_state(), "picked": bool(picked)})
                if path == "/api/signin":
                    return self._send(200, set_signin(str(body.get("platform", "")), body.get("browser") or None))
                if path == "/api/open-settings":  # only the fixed pages in signin.SETTINGS_PAGES
                    return self._send(200, {"ok": signin.open_settings(str(body.get("page", "")))})
                if path == "/api/update" and updater:
                    action = body.get("action")
                    if action == "auto":  # the "check for updates" switch
                        engine.config.check_updates = bool(body.get("enabled"))
                        engine.config.save()
                    if action == "check" or (action == "auto" and engine.config.check_updates):
                        threading.Thread(target=updater.check, kwargs={"force": True}, daemon=True).start()
                    if action == "install":
                        return self._send(202, updater.start_install())
                    if action == "restart_now":
                        return self._send(200, updater.restart_now())
                    if action == "seen":
                        return self._send(200, updater.seen())
                    return self._send(200, updater.snapshot())
                if path == "/api/pause":
                    queue.pause(); return self._send(200, {"paused": True})
                if path == "/api/resume":
                    queue.resume(); return self._send(200, {"paused": False})
                if path == "/api/reveal":  # only files O3in saved in this run
                    job = next((j for j in queue.jobs() if j.id == int(body.get("id", 0))), None)
                    if not job or not job.files:
                        raise ValueError("Nothing to show for this download.")
                    reveal(job.files[0])
                    return self._send(200, {"ok": True})
                if path == "/api/cancel":
                    return self._send(200, {"ok": queue.cancel(int(body.get("id", 0)))})
                self._send(404, {"error": "not found"})
            except urls.InvalidURL as e:
                self._send(422, {"error": str(e), "reason": "invalid_url"})
            except EngineError as e:
                self._send(422, e.to_dict())
            except (ValueError, KeyError, json.JSONDecodeError) as e:
                self._send(400, {"error": str(e)})

    return Handler


class _Server(ThreadingHTTPServer):
    daemon_threads = True    # request threads never block shutdown
    block_on_close = False


class Running:
    """A started O3in server: its URL, plus how to stop it cleanly."""

    def __init__(self, httpd: _Server, queue: DownloadQueue, url: str, hooks: dict | None = None):
        self.httpd, self.queue, self.url = httpd, queue, url
        self.hooks = hooks if hooks is not None else {}  # the desktop window adds choose_folder

    def serve_forever(self) -> None:
        self.httpd.serve_forever()

    def stop(self) -> None:
        self.httpd.shutdown()

    def close(self) -> None:
        self.queue.shutdown()
        self.httpd.server_close()
        signin.forget_cookies()  # nothing from your browser stays in memory


def start(config: Config, host: str = "127.0.0.1", port: int = 8733) -> Running:
    """Bind the server (port 0 picks a free port) without serving yet."""
    engine = Engine(config)
    queue = DownloadQueue(engine)
    hooks: dict = {}
    updated_from = None
    if runtime.frozen() and config.last_version != __version__:  # only the installed app updates
        updated_from = config.last_version  # None on the first run
        config.last_version = __version__
        try:
            config.save()
        except OSError:
            pass
    updater = Updater(enabled=lambda: engine.config.check_updates, updated_from=updated_from,
                      busy=lambda: sum(j.status not in ("done", "failed", "cancelled") for j in queue.jobs()))
    if host not in ("127.0.0.1", "localhost", "::1"):
        print(f"Warning: listening on {host} makes O3in reachable from other devices on your network. "
              "Use the default 127.0.0.1 unless you really need that.")
    try:
        httpd = _Server((host, port), make_handler(engine, queue, set(), updater=updater, hooks=hooks))
    except OSError as e:
        queue.shutdown()
        if e.errno in (48, 98, 10048):  # address in use: macOS, Linux, Windows
            raise SystemExit(f"Port {port} is already in use. Another O3in may still be running; "
                             f"stop it with Ctrl+C, or use --port {port + 1}.")
        raise
    port = httpd.server_address[1]
    allowed = {f"{host}:{port}", f"localhost:{port}", f"127.0.0.1:{port}"}
    httpd.RequestHandlerClass = make_handler(engine, queue, allowed, updater=updater, hooks=hooks)
    if runtime.frozen():  # the installed app; from source, update with git/pip
        updater.run_background()
    url = f"http://{'127.0.0.1' if host in ('0.0.0.0', '') else host}:{port}/"
    return Running(httpd, queue, url, hooks)


def serve(config: Config, host: str = "127.0.0.1", port: int = 8733, open_browser: bool = True):
    running = start(config, host, port)
    print(f"O3in running at {running.url}  (Ctrl+C to stop)")
    if open_browser:
        threading.Timer(0.5, webbrowser.open, args=(running.url,)).start()
    try:
        running.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        running.close()
