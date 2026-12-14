import os
import shutil
from pathlib import Path

import pytest

from o3in import urls
from o3in.adapters.gallerydl import parse_dump
from o3in.adapters.ytdlp import info_to_post
from o3in.merge import build_merge_command
from o3in.quality import (ContainerIncompatible, MediaFormat, Mode, Preferences, QualityUnavailable,
                          compatible_containers, from_ytdlp, select)
from o3in.sanitize import render_template, safe_component, safe_join


# ------------------------------------------------------------------ urls
@pytest.mark.parametrize("u,platform", [
    ("https://www.youtube.com/watch?v=abc", "youtube"),
    ("youtu.be/abc", "youtube"),
    ("https://m.youtube.com/shorts/abc", "youtube"),
    ("https://www.instagram.com/reel/xyz/", "instagram"),
    ("https://fb.watch/abc", "facebook"),
    ("https://twitter.com/a/status/1", "x"),
    ("https://x.com/a/status/1", "x"),
    ("https://pin.it/abc", "pinterest"),
    ("https://www.reddit.com/r/pics/comments/abc123/title/", "reddit"),
    ("https://old.reddit.com/r/videos/comments/abc/x/", "reddit"),
    ("https://v.redd.it/abc123", "reddit"),
    ("https://i.redd.it/abc.jpg", "reddit"),
    ("https://redd.it/abc123", "reddit"),
    ("https://www.pinterest.co.uk/pin/1/", "pinterest"),
])
def test_detect(u, platform):
    assert urls.validate(u).platform == platform


@pytest.mark.parametrize("bad", [
    "", "ftp://youtube.com/x", "javascript:alert(1)", "https://user:pw@youtube.com/x",
    "http://127.0.0.1/x", "http://192.168.1.1/a", "http://localhost:8000", "https://evil-youtube.com/x",
    "https://youtube.com.evil.io/x", "https://example.com/" + "a" * 3000,
    "https://www.threads.net/@a/post/b",  # Threads was removed
])
def test_reject(bad):
    with pytest.raises(urls.InvalidURL):
        urls.validate(bad)


def test_extract_urls():
    text = "see https://youtu.be/a, and (https://x.com/b/status/1). dup https://youtu.be/a"
    assert urls.extract_urls(text) == ["https://youtu.be/a", "https://x.com/b/status/1"]


# -------------------------------------------------------------- sanitize
def test_sanitize():
    assert safe_component('a/b\\c:d*?"<>|') == "a_b_c_d______"
    assert safe_component("CON") == "_CON"
    assert safe_component("..") == "untitled"
    assert len(safe_component("é" * 400).encode()) <= 150


def test_safe_join_stays_inside(tmp_path):
    p = safe_join(tmp_path, "..", "../../etc", "passwd")
    assert tmp_path.resolve() in p.parents


def test_template():
    assert render_template("{platform}/{uploader}", {"platform": "x", "uploader": None}) == ["x", "unknown"]


# --------------------------------------------------------------- quality
def V(id, h, codec="avc1.640028", dr="SDR", fps=30, tbr=1000, size=None, w=None):
    return MediaFormat(id=id, height=h, width=w or h * 16 // 9, fps=fps, vcodec=codec, acodec="none",
                       dynamic_range=dr, tbr=tbr, filesize=size)


def A(id, codec="mp4a.40.2", abr=128, size=None):
    return MediaFormat(id=id, vcodec="none", acodec=codec, abr=abr, filesize=size)


FORMATS = [
    V("137", 1080, tbr=4000, size=100), V("248", 1080, "vp09.00.40.08", tbr=3000, size=80),
    V("313", 2160, "vp09.00.50.08", tbr=16000, size=400), V("701", 2160, "av01.0.13M.10", dr="HDR10", tbr=20000, size=500),
    V("18", 360, tbr=500, size=10), V("160", 144, tbr=100, size=2),
    A("140", abr=129, size=5), A("251", "opus", abr=160, size=6),
]


def test_original_picks_highest_with_hdr():
    s = select(FORMATS)
    assert s.video.id == "701" and s.audio.id == "251"
    assert s.needs_merge and s.format_spec == "701+251"
    assert s.container in ("webm", "mkv", "mp4")


def test_exact_height_never_downgrades():
    with pytest.raises(QualityUnavailable) as e:
        select(FORMATS, Preferences(mode=Mode.CUSTOM, exact_height=4320))
    assert e.value.available


def test_hdr_request_unavailable():
    with pytest.raises(QualityUnavailable):
        select(FORMATS, Preferences(mode=Mode.CUSTOM, dynamic_range="DV"))


def test_custom_codec_and_height():
    s = select(FORMATS, Preferences(mode=Mode.CUSTOM, exact_height=1080, vcodec="h264"))
    assert s.video.id == "137"


def test_balanced_and_data_saver():
    assert select(FORMATS, Preferences(mode=Mode.BALANCED)).video.short_side == 1080
    assert select(FORMATS, Preferences(mode=Mode.DATA_SAVER)).video.id == "18"


def test_audio_only_and_video_only():
    s = select(FORMATS, Preferences(mode=Mode.AUDIO_ONLY))
    assert s.video is None and s.audio.id == "251" and s.container == "opus"
    s = select(FORMATS, Preferences(mode=Mode.VIDEO_ONLY))
    assert s.audio is None and s.video.id == "701"


def test_portrait_shorts_use_short_side():
    s = select([V("a", 1920, w=1080), V("b", 1280, w=720), A("x")])
    assert s.video.id == "a" and s.video.label().startswith("1080p")


def test_wide_films_are_named_by_their_resolution_class():
    from o3in.quality import MediaFormat
    size = lambda w, h: MediaFormat(id="v", width=w, height=h, vcodec="avc1").resolution
    assert size(3840, 2026) == size(3840, 1608) == size(4096, 2160) == 2160
    assert size(1920, 800) == 1080 and size(2560, 1072) == 1440 and size(1280, 544) == 720
    assert size(1080, 1920) == size(1080, 2400) == 1080  # tall phone videos keep their own size
    assert size(720, 576) == 576 and size(640, 480) == 480
    wide = MediaFormat(id="w", width=3840, height=2026, vcodec="avc1")
    assert wide.label().startswith("2160p 4K") and wide.to_dict()["resolution"] == 2160
    assert select([wide, A("x")], Preferences(mode=Mode.CUSTOM, exact_height=2160)).video.id == "w"


def test_container_compat():
    h264, vp9, aac, opus = V("v", 1080), V("v", 1080, "vp9"), A("a"), A("a", "opus")
    assert select([h264, aac]).container == "mp4"
    assert select([vp9, opus]).container == "webm"
    assert "webm" not in compatible_containers(h264, aac)
    with pytest.raises(ContainerIncompatible):
        select([h264, aac], Preferences(mode=Mode.CUSTOM, container="webm"))


def test_filesize_limit():
    s = select(FORMATS, Preferences(max_filesize=120))
    assert s.video.filesize + s.audio.filesize <= 120


def test_muxed_only_source():
    m = MediaFormat(id="hd", height=720, width=1280, vcodec="avc1", acodec="mp4a.40.2", tbr=2000)
    s = select([m])
    assert s.video is m and s.audio is None and not s.needs_merge


def test_prefers_unprocessed_audio_over_drc():
    drc = MediaFormat(id="140-drc", vcodec="none", acodec="mp4a.40.2", abr=129.5, note="medium, DRC")
    orig = MediaFormat(id="140", vcodec="none", acodec="mp4a.40.2", abr=129.4, note="medium")
    assert select([V("v", 360), drc, orig]).audio.id == "140"


def test_audio_paired_to_video_container():
    vp9 = V("v", 2160, "vp9")
    aac, opus = A("140", abr=129.5), A("251", "opus", abr=129.0)
    s = select([vp9, aac, opus])
    assert s.audio.id == "251" and s.container == "webm"
    # but never accept clearly worse audio just to match
    assert select([vp9, A("140", abr=256), A("251", "opus", abr=128)]).audio.id == "140"


def test_from_ytdlp_unknown_codecs():
    f = from_ytdlp({"format_id": "x", "height": 720, "ext": "mp4", "vcodec": None, "acodec": None})
    assert f.has_video and f.has_audio


# --------------------------------------------------------------- adapters
def test_info_to_post_skips_drm_and_storyboards():
    info = {"id": "abc", "title": "T", "uploader": "U", "formats": [
        {"format_id": "sb0", "ext": "mhtml", "format_note": "storyboard", "vcodec": "none", "acodec": "none"},
        {"format_id": "drm", "height": 1080, "vcodec": "avc1", "acodec": "none", "has_drm": True},
        {"format_id": "137", "height": 1080, "width": 1920, "vcodec": "avc1", "acodec": "none", "ext": "mp4"},
        {"format_id": "140", "vcodec": "none", "acodec": "mp4a.40.2", "ext": "m4a", "abr": 128},
    ]}
    post = info_to_post(info, "https://youtube.com/watch?v=abc", "youtube")
    assert [f.id for f in post.items[0].formats] == ["137", "140"]


def test_info_to_post_carousel():
    info = {"_type": "playlist", "id": "p", "entries": [
        {"id": "1", "formats": [{"format_id": "v", "height": 1080, "width": 1080, "vcodec": "avc1", "acodec": "aac", "ext": "mp4"}]},
        {"id": "2", "formats": [{"format_id": "v", "height": 640, "width": 640, "vcodec": "avc1", "acodec": "aac", "ext": "mp4"}]},
    ]}
    post = info_to_post(info, "https://instagram.com/p/x", "instagram")
    assert len(post.items) == 2 and post.items[1].index == 1


def test_gallerydl_parse():
    meta, files = parse_dump([[2, {"id": 5, "title": "Pin"}], [3, "https://i.pinimg.com/originals/a.jpg", {"extension": "jpg"}]])
    assert meta["id"] == 5 and files[0]["url"].endswith("a.jpg")


# ------------------------------------------------------------------ merge
def test_merge_is_stream_copy():
    cmd = build_merge_command(Path("v.mp4"), Path("a.m4a"), Path("o.mp4"), "mp4")
    assert cmd[cmd.index("-c") + 1] == "copy"
    assert "-vf" not in cmd and "-crf" not in cmd and "-b:v" not in cmd


# ------------------------------------------------------- capabilities / web
from o3in.adapters.base import MediaItem, PostInfo
from o3in.capabilities import capabilities
from o3in.web import check_links, selection_summary


def _post(items):
    return PostInfo(url="u", platform="youtube", id="1", items=items)


def test_capabilities_video_post_offers_only_real_options():
    c = capabilities(_post([MediaItem(0, "video", FORMATS)]))
    assert c["kind"] == "video" and c["heights"][0] == 2160
    assert c["dynamic_ranges"] == ["HDR10", "SDR"]
    assert "balanced" in c["modes"] and "audio_only" in c["modes"] and "images_only" not in c["modes"]


def test_capabilities_image_gallery():
    c = capabilities(_post([MediaItem(0, "image", image_url="a"), MediaItem(1, "image", image_url="b")]))
    assert c["kind"] == "gallery" and c["modes"] == ["original", "complete_post"]


def test_check_links_mixed():
    out = check_links("https://youtu.be/a  https://example.com/x  http://127.0.0.1/")
    assert [l["ok"] for l in out] == [True, False, False]
    assert out[0]["platform_name"] == "YouTube"


def test_selection_summary_reports_not_downgrades():
    post = _post([MediaItem(0, "video", FORMATS)])
    s = selection_summary(post, Preferences(mode=Mode.CUSTOM, exact_height=4320))
    assert not s["ok"] and s["items"][0]["available"]
    s = selection_summary(post, Preferences())
    assert s["ok"] and s["estimated_bytes"] == 506


def test_exact_fps_and_container_caps():
    fs = [V("a", 1080, fps=60), V("b", 1080, fps=30, tbr=1), V("c", 1080, "vp9", fps=60), A("140"), A("251", "opus")]
    assert select(fs, Preferences(mode=Mode.CUSTOM, exact_fps=30)).video.id == "b"
    assert capabilities(_post([MediaItem(0, "video", fs)]))["containers"] == ["mp4", "webm", "mkv"]


# ------------------------------------------------------------ public only
from o3in import access
from o3in.engine import Engine, EngineError


@pytest.mark.parametrize("u", [
    "https://www.instagram.com/stories/someone/1234567890/",
    "https://www.instagram.com/stories/highlights/1789/",
    "https://www.facebook.com/stories/123/",
])
def test_story_links_accepted_but_marked_signin_only(u):
    s = urls.validate(u)
    assert urls.signin_only_reason(s.platform, s.url)


@pytest.mark.parametrize("u", ["https://www.instagram.com/direct/inbox/", "https://www.youtube.com/feed/subscriptions"])
def test_non_post_pages_refused(u):
    with pytest.raises(urls.LoginRequired):
        urls.validate(u)


def test_public_post_links_still_allowed():
    for u in ("https://www.instagram.com/p/abc/", "https://www.instagram.com/reel/abc/",
              "https://www.instagram.com/someone/", "https://www.youtube.com/shorts/abc"):
        assert urls.validate(u)


@pytest.mark.parametrize("msg,reason", [
    ("\x1b[0;31mERROR:\x1b[0m [instagram:story] You need to log in to access this content. Use --cookies-from-browser", "login_required"),
    ("[instagram] abc: This account is private", "private"),
    ("[youtube] x: Sign in to confirm your age. This video may be inappropriate for some users.", "age_restricted"),
    ("[youtube] x: Video unavailable", "unavailable"),
    ("HTTP Error 429: Too Many Requests", "rate_limited"),
    ("something odd", "unsupported"),
    ("[Instagram] X: Instagram sent an empty media response. Check if this post is accessible in your browser without being logged-in. If it is not, then use --cookies", "not_public"),
])
def test_classify(msg, reason):
    assert access.classify(msg) == reason


def test_clean_strips_colour_codes():
    assert access.clean("\x1b[0;31mERROR:\x1b[0m boom") == "boom"
    assert access.clean("[0;31mERROR:[0m boom") == "boom"


class _Fail:
    def __init__(self, name, msg):
        self.name, self.msg, self.calls = name, msg, 0
    def available(self): return True
    def analyse(self, url, platform):
        from o3in.adapters.base import AdapterError
        self.calls += 1
        raise AdapterError(self.msg)


def test_engine_reports_login_not_vague_fallback():
    eng = Engine.__new__(Engine)
    from o3in.config import Config
    eng.config = Config()
    first = _Fail("yt-dlp", "\x1b[0;31mERROR:\x1b[0m You need to log in to access this content.")
    second = _Fail("gallery-dl", "No downloadable media found (it may be private or removed).")
    eng.adapters = {"yt-dlp": first, "gallery-dl": second}
    with pytest.raises(EngineError) as e:
        eng.analyse("https://www.instagram.com/p/abc/")
    assert e.value.reason == "login_required"
    assert str(e.value).startswith(access.MESSAGES["login_required"]) and "Log in to Instagram" in str(e.value)
    assert "\x1b" not in (e.value.detail or "") and "[0;31m" not in (e.value.detail or "")
    assert second.calls == 0  # no point asking another anonymous extractor


def test_adapters_anonymous_unless_platform_signed_in():
    from o3in.adapters.ytdlp import YtDlpAdapter
    from http.cookiejar import Cookie
    from o3in import signin
    ad = YtDlpAdapter(lambda p: {"instagram": "firefox"}.get(p))
    o = ad._base_opts("instagram")
    assert o["cookiesfrombrowser"] is None and o["cookiefile"] is None and not o["usenetrc"] and o["password"] is None

    def ck(name, domain):
        return Cookie(0, name, "v", None, False, domain, True, True, "/", False, True, None, False, None, None, {})
    asked = []
    orig = signin.platform_cookies
    signin.platform_cookies = lambda p, b: asked.append((p, b)) or [ck("sessionid", ".instagram.com")]
    try:
        with ad._ydl(ad._base_opts("youtube"), "youtube") as y:
            assert len(y.cookiejar) == 0
        with ad._ydl(ad._base_opts("instagram"), "instagram") as y:
            assert [c.name for c in y.cookiejar] == ["sessionid"]
    finally:
        signin.platform_cookies = orig
    assert asked == [("instagram", "firefox")]


def test_signin_cookies_are_scoped_to_the_platform(monkeypatch):
    from http.cookiejar import Cookie
    import yt_dlp.cookies as yc
    from o3in import signin

    def ck(name, domain):
        return Cookie(0, name, "v", None, False, domain, True, True, "/", False, True, None, False, None, None, {})
    calls = []
    monkeypatch.setattr(yc, "extract_cookies_from_browser",
                        lambda *a, **k: calls.append(1) or [ck("sessionid", ".instagram.com"), ck("bank", ".mybank.com"),
                                                            ck("x", "www.instagram.com"), ck("evil", ".notinstagram.com")])
    signin.forget_cookies()
    got = signin.platform_cookies("instagram", "brave")
    assert sorted(c.name for c in got) == ["sessionid", "x"]
    signin.platform_cookies("instagram", "brave")
    assert len(calls) == 1  # served from memory the second time
    signin.forget_cookies()
    assert signin.gallerydl_args("brave", "instagram") == ["--cookies-from-browser", "brave/.instagram.com"]


def test_story_without_signin_explains_how_without_network():
    eng = Engine.__new__(Engine)
    from o3in.config import Config
    eng.config = Config()
    first = _Fail("yt-dlp", "should not be called")
    eng.adapters = {"yt-dlp": first, "gallery-dl": first}
    with pytest.raises(EngineError) as e:
        eng.analyse("https://www.instagram.com/stories/someone/123/")
    d = e.value.to_dict()
    assert first.calls == 0 and d["reason"] == "login_required" and d["can_sign_in"]
    assert "Log in to Instagram" in d["error"] and d["browser"] is None


def test_signed_in_failure_names_the_browser():
    eng = Engine.__new__(Engine)
    from o3in.config import Config
    eng.config = Config(signin={"instagram": "safari"})
    eng.adapters = {"yt-dlp": _Fail("yt-dlp", "You need to log in to access this content"),
                    "gallery-dl": _Fail("gallery-dl", "x")}
    with pytest.raises(EngineError) as e:
        eng.analyse("https://www.instagram.com/p/abc/")
    assert "Safari" in str(e.value) and e.value.browser == "safari"


def test_unreadable_browser_cookies_classified():
    assert access.classify("Operation not permitted: '/Users/x/Library/Cookies/Cookies.binarycookies'") == "signin_failed"
    assert access.classify("could not find chrome cookies database in \"/x\"") == "signin_failed"


def test_macos_block_message_names_host_app(monkeypatch):
    from o3in import signin
    monkeypatch.setattr(signin, "macos_blocked", lambda b: True)
    monkeypatch.setenv("__CFBundleIdentifier", "com.apple.Terminal")
    r = signin.check("instagram", "brave")
    assert r.status == "error" and "Full Disk Access" in r.message and "turn on Terminal" in r.message
    assert "keychain" not in r.message


def test_signed_in_empty_story_is_not_blamed_on_signin():
    eng = Engine.__new__(Engine)
    from o3in.config import Config
    eng.config = Config(signin={"instagram": "brave"})
    eng.adapters = {"yt-dlp": _Fail("yt-dlp", "[instagram:story] You need to log in to access this content"),
                    "gallery-dl": _Fail("gallery-dl", "No downloadable media found")}
    with pytest.raises(EngineError) as e:
        eng.analyse("https://www.instagram.com/stories/someone/123/")
    msg = str(e.value)
    assert e.value.reason == "story_unavailable" and msg.startswith("This Instagram story isn't available")
    assert "24 hours" in msg and "sign-in" not in msg.lower()
    assert not e.value.to_dict()["can_sign_in"]


def test_signed_in_story_uses_gallerydl_first():
    from o3in.adapters.base import MediaItem, PostInfo
    from o3in.config import Config

    class _Ok:
        name, calls = "gallery-dl", 0
        def available(self): return True
        def analyse(self, url, platform):
            self.calls += 1
            return PostInfo(url=url, platform=platform, id="1", items=[MediaItem(index=0, kind="video")],
                            adapter="gallery-dl")

    eng = Engine.__new__(Engine)
    eng.config = Config(signin={"instagram": "brave"})
    ytdlp, gdl = _Fail("yt-dlp", "[instagram:story] You need to log in to access this content"), _Ok()
    eng.adapters = {"yt-dlp": ytdlp, "gallery-dl": gdl}
    post = eng.analyse("https://www.instagram.com/stories/someone/")
    assert post.adapter == "gallery-dl" and gdl.calls == 1 and ytdlp.calls == 0


def test_gallerydl_story_dump_uses_still_and_date():
    from o3in.adapters.gallerydl import GalleryDlAdapter
    import subprocess, json as _json
    dump = [[2, {"post_date": "2026-12-04 08:57:01", "user": {"username": "someone"}}],
            [3, "https://cdn/v.mp4", {"extension": "mp4", "display_url": "https://cdn/still.jpg", "id": 9, "media_id": 77}]]
    from o3in import merge
    from o3in.merge import StreamProps
    monkey = merge.probe
    merge.probe = lambda url, timeout=120: {
        "video": [StreamProps(codec="h264", width=720, height=1280, fps="30/1", pix_fmt=None, color_transfer=None,
                              color_primaries=None, sample_rate=None, channels=None)],
        "audio": [StreamProps(codec="aac", width=None, height=None, fps=None, pix_fmt=None, color_transfer=None,
                              color_primaries=None, sample_rate="44100", channels=2)]}
    a = GalleryDlAdapter()
    a._run = lambda *args, **kw: subprocess.CompletedProcess([], 0, _json.dumps(dump), "")
    post = a.analyse("https://www.instagram.com/stories/someone/", "instagram")
    assert post.uploader == "someone" and post.timestamp == 1796374621
    from datetime import datetime
    when = datetime.fromtimestamp(1796374621)
    assert post.title == f"Story of someone · {when.day} {when:%b %Y, %H.%M}" and post.id == "77"
    assert post.items[0].kind == "video" and post.items[0].image_url == "https://cdn/still.jpg"
    assert post.thumbnails == ["https://cdn/still.jpg"]
    merge.probe = monkey
    from o3in.capabilities import capabilities
    f = post.items[0].formats[0]
    assert (f.vcodec, f.acodec, f.height, f.fps) == ("h264", "aac", 1280, 30.0)
    caps = capabilities(post)
    assert caps["kind"] == "video" and caps["has_video"] and caps["has_audio"]
    assert caps["modes"] == ["original", "complete_post"] and caps["containers"] == ["mp4"]
    from o3in.adapters.gallerydl import served_container
    assert served_container(post, 0) == "mp4"


def test_dash_manifest_streams_become_formats():
    from o3in.adapters.gallerydl import dash_formats
    mpd = ('<MPD xmlns="urn:mpeg:dash:schema:mpd:2011"><Period>'
           '<AdaptationSet mimeType="video/mp4" frameRate="30/1">'
           '<Representation id="v1" codecs="avc1.64001F" width="720" height="1280" bandwidth="1500000"/></AdaptationSet>'
           '<AdaptationSet mimeType="audio/mp4"><Representation id="a1" codecs="mp4a.40.2" '
           'audioSamplingRate="44100" bandwidth="128000"/></AdaptationSet></Period></MPD>')
    v, a = dash_formats(mpd, 0)
    assert v.has_video and not v.has_audio and (v.short_side, v.fps) == (720, 30.0)
    assert a.has_audio and not a.has_video and a.asr == 44100


def test_web_api_needs_the_page_token_and_same_origin():
    import gzip as _gz, http.client, threading
    from o3in.web import _Server, make_handler

    class _Q:
        paused = False
        def jobs(self): return []
    eng = type("E", (), {"config": None})()
    srv = _Server(("127.0.0.1", 0), make_handler(eng, _Q(), set(), token="t0k"))
    port = srv.server_address[1]
    allowed = f"127.0.0.1:{port}"
    srv.RequestHandlerClass = make_handler(eng, _Q(), {allowed}, token="t0k")
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def req(method, path, headers=None, body=None):
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        c.request(method, path, body=body, headers={"Host": allowed, **(headers or {})})
        r = c.getresponse(); data = r.read(); c.close()
        return r.status, dict(r.getheaders()), data
    try:
        st, h, body = req("GET", "/", {"Accept-Encoding": "gzip"})
        assert st == 200 and h["Content-Encoding"] == "gzip" and b'content="t0k"' in _gz.decompress(body)
        assert "frame-ancestors 'none'" in h["Content-Security-Policy"] and h["Cache-Control"] == "no-store"
        assert req("GET", "/api/jobs")[0] == 403
        assert req("GET", "/api/jobs", {"X-O3in-Token": "wrong"})[0] == 403
        assert req("GET", "/api/jobs", {"X-O3in-Token": "t0k"})[0] == 200
        assert req("GET", "/api/jobs", {"X-O3in-Token": "t0k", "Sec-Fetch-Site": "cross-site"})[0] == 403
        assert req("GET", "/api/jobs", {"X-O3in-Token": "t0k", "Origin": "https://evil.example"})[0] == 403
        assert req("POST", "/api/check", {"X-O3in-Token": "t0k", "Content-Type": "text/plain"}, b"{}")[0] == 415
        assert req("GET", "/api/jobs", {"X-O3in-Token": "t0k", "Host": "evil.example"})[0] == 403
    finally:
        srv.shutdown(); srv.server_close()


def test_post_cache_is_small_and_lru():
    from o3in.web import PostCache
    c = PostCache(max_items=2)
    c.put("a", 1); c.put("b", 2); c.get("a"); c.put("c", 3)
    assert c.get("a") == 1 and c.get("b") is None and c.get("c") == 3


def test_signed_in_without_streams_falls_back_to_public():
    from o3in.adapters.base import AdapterError, MediaItem, PostInfo
    from o3in.adapters.ytdlp import ANON_KEY, YtDlpAdapter
    from o3in.quality import MediaFormat
    ad = YtDlpAdapter(lambda p: "brave")
    seen = []

    def fake(url, platform, anonymous):
        seen.append(anonymous)
        if not anonymous:
            raise AdapterError("[youtube] x: Requested format is not available")
        return PostInfo(url=url, platform=platform, id="x", adapter="yt-dlp", raw={ANON_KEY: True},
                        items=[MediaItem(index=0, kind="video", formats=[MediaFormat(id="18", vcodec="avc1", acodec="mp4a")])])
    ad._analyse = fake
    post = ad.analyse("https://www.youtube.com/watch?v=x", "youtube")
    assert seen == [False, True] and post.raw[ANON_KEY]

    ad._analyse = lambda url, platform, anonymous: (_ for _ in ()).throw(AdapterError("Private video. Sign in"))
    with pytest.raises(AdapterError, match="Private"):
        ad.analyse("https://www.youtube.com/watch?v=x", "youtube")


def _wikimedia_like():
    from o3in.quality import from_ytdlp
    raw = [
        {"format_id": "0", "ext": "webm", "protocol": "https", "vcodec": "vp9", "acodec": "opus", "width": 426, "height": 240, "tbr": 383, "filesize": 30_000_000},
        {"format_id": "1", "ext": "mov", "protocol": "https", "vcodec": "mp4v", "acodec": "none", "width": 640, "height": 360, "tbr": 1636, "filesize": 129_000_000},
        {"format_id": "2", "ext": "webm", "protocol": "https", "vcodec": "vp9", "acodec": "opus", "width": 854, "height": 480, "tbr": 1218, "filesize": 96_000_000},
        {"format_id": "3", "ext": "mpd", "protocol": "https", "width": 1920, "height": 1080, "tbr": -1, "filesize": -79319},
        {"format_id": "4", "ext": "webm", "protocol": "https", "vcodec": "vp9", "acodec": "opus", "width": 1920, "height": 1080, "tbr": 3788, "filesize": 300_000_000},
        {"format_id": "source", "ext": "webm", "protocol": "https", "width": 4000, "height": 2250, "filesize": 2_964_000_000},
    ]
    return raw, from_ytdlp


def test_manifest_files_are_not_media():
    from o3in.adapters.ytdlp import _usable_formats
    raw, _ = _wikimedia_like()
    ids = [f.id for f in _usable_formats({"formats": raw})]
    assert "3" not in ids and ids == ["0", "1", "2", "4", "source"]


def test_no_second_video_just_for_its_sound():
    from o3in.adapters.ytdlp import _usable_formats
    raw, _ = _wikimedia_like()
    fmts = _usable_formats({"formats": raw})
    s = select(fmts, Preferences(mode=Mode.DATA_SAVER))
    assert s.video.id == "2" and s.audio is None  # 480p with its own sound, not 360p silent + a 1080p file
    s = select(fmts, Preferences(mode=Mode.BALANCED))
    assert s.video.id == "4" and s.audio is None
    s = select(fmts, Preferences(mode=Mode.AUDIO_ONLY))
    assert s.video is None and s.audio.id == "0" and "copied out unchanged" in " ".join(s.notes)


def test_negative_sizes_mean_unknown():
    _, from_ytdlp = _wikimedia_like()
    f = from_ytdlp({"format_id": "x", "ext": "webm", "vcodec": "vp9", "tbr": -1, "filesize": -5})
    assert f.tbr is None and f.filesize is None


def test_unreadable_signin_still_opens_public_posts():
    from o3in.adapters.base import AdapterError, MediaItem, PostInfo
    from o3in.adapters.ytdlp import ANON_KEY, YtDlpAdapter
    from o3in.quality import MediaFormat
    ad = YtDlpAdapter(lambda p: "brave")

    def fake(url, platform, anonymous):
        if not anonymous:
            raise AdapterError("Couldn't read the Brave cookies database: PermissionError")
        return PostInfo(url=url, platform=platform, id="x", adapter="yt-dlp", raw={ANON_KEY: True},
                        items=[MediaItem(index=0, kind="video", formats=[MediaFormat(id="18", vcodec="avc1", acodec="mp4a")])])
    ad._analyse = fake
    assert ad.analyse("https://www.youtube.com/watch?v=x", "youtube").raw[ANON_KEY]


def test_packaged_app_names_itself_for_full_disk_access(monkeypatch):
    from o3in import runtime, signin
    monkeypatch.setattr(runtime, "frozen", lambda: True)
    msg = signin.blocked_help("brave")
    assert "turn on O3in" in msg and "start O3in again" not in msg


def test_app_entry_dispatches_without_opening_a_window(capsys):
    from o3in import app, runtime
    seen = []
    orig = runtime.run_gallery_dl
    runtime.run_gallery_dl = lambda argv: seen.append(argv) or 0
    try:
        assert app.main([runtime.GALLERY_DL_FLAG, "--version"]) == 0 and seen == [["--version"]]
    finally:
        runtime.run_gallery_dl = orig
    assert app.main(["--version"]) == 0 and "O3in" in capsys.readouterr().out


def test_frozen_app_runs_gallery_dl_through_itself(monkeypatch):
    import sys as _sys
    from o3in import runtime
    from o3in.adapters import gallerydl
    monkeypatch.setattr(runtime, "frozen", lambda: True)
    assert gallerydl._cmd() == [_sys.executable, runtime.GALLERY_DL_FLAG]


def test_server_can_pick_a_free_port():
    from o3in.config import Config
    from o3in.web import start
    r = start(Config(), "127.0.0.1", 0)
    try:
        port = int(r.url.rsplit(":", 1)[1].strip("/"))
        assert port > 0 and r.url == f"http://127.0.0.1:{port}/"
    finally:
        r.close()


def test_windows_chromium_signin_help_points_to_firefox(monkeypatch):
    from o3in import signin
    monkeypatch.setattr(signin.os, "name", "nt")
    monkeypatch.setattr(signin.sys, "platform", "win32")
    msg = signin.unreadable_help("chrome")
    assert "Firefox" in msg and "Close" not in msg


def test_gallerydl_child_output_is_utf8(monkeypatch):
    import subprocess as sp
    from o3in.adapters import gallerydl
    seen = {}
    monkeypatch.setattr(gallerydl, "_cmd", lambda: ["gallery-dl"])
    monkeypatch.setattr(gallerydl.subprocess, "run", lambda cmd, **kw: seen.update(kw) or sp.CompletedProcess(cmd, 0, "", ""))
    gallerydl.GalleryDlAdapter()._run(["--version"])
    assert seen["encoding"] == "utf-8" and seen["env"]["PYTHONIOENCODING"] == "utf-8"


def test_linux_app_hands_library_paths_back_to_the_system():
    import os
    from o3in import runtime
    b = Path("/opt/o3in/_internal")
    join = os.pathsep.join  # ':' on Linux; the test also runs on Windows (';')
    env = {"LD_LIBRARY_PATH": f"{b}", "LD_LIBRARY_PATH_ORIG": "/usr/local/lib",
           "GI_TYPELIB_PATH": f"{b}/gi_typelibs", "GTK_DATA_PREFIX": str(b),
           "XDG_DATA_DIRS": join([f"{b}/share", "/usr/share"]), "PATH": join([f"{b}/bin", "/usr/bin"])}
    runtime.use_system_libraries(env, b)
    assert env == {"LD_LIBRARY_PATH": "/usr/local/lib", "XDG_DATA_DIRS": "/usr/share",
                   "PATH": join([f"{b}/bin", "/usr/bin"])}  # PATH keeps the bundled ffmpeg
    env = {"LD_LIBRARY_PATH": str(b)}
    runtime.use_system_libraries(env, b)
    assert env == {}


def test_app_dispatches_window_check(monkeypatch):
    from o3in import app, runtime
    monkeypatch.setattr(runtime, "check_window", lambda: 7)
    assert app.main([runtime.CHECK_WINDOW_FLAG]) == 7


def test_linux_app_lists_system_typelib_folders(tmp_path):
    import os
    from o3in import runtime
    debian, fedora, missing = tmp_path / "deb", tmp_path / "fed", tmp_path / "none"
    debian.mkdir(); fedora.mkdir()
    env = {}
    runtime.add_system_typelibs(env, (str(debian), str(fedora), str(missing)))
    assert env["GI_TYPELIB_PATH"] == os.pathsep.join([str(debian), str(fedora)])
    env = {"GI_TYPELIB_PATH": "/mine"}  # a folder the person set stays first
    runtime.add_system_typelibs(env, (str(fedora),))
    assert env["GI_TYPELIB_PATH"] == os.pathsep.join(["/mine", str(fedora)])
    env = {}
    runtime.add_system_typelibs(env, (str(missing),))
    assert env == {}
    own = tmp_path / "own"; own.mkdir()  # the app's copies go after every system folder
    env = {}
    runtime.add_system_typelibs(env, (str(debian), str(fedora)), fallback=own)
    assert env["GI_TYPELIB_PATH"] == os.pathsep.join([str(debian), str(fedora), str(own)])


def test_only_known_settings_pages_open(monkeypatch):
    import subprocess
    from o3in import signin
    calls = []
    monkeypatch.setattr(signin.sys, "platform", "darwin")
    monkeypatch.setattr(subprocess, "run", lambda cmd, **k: calls.append(cmd) or subprocess.CompletedProcess(cmd, 0))
    assert signin.open_settings("full_disk_access") is True
    assert calls == [["open", signin.SETTINGS_PAGES["full_disk_access"]]]
    assert signin.open_settings("https://example.com") is False  # never anything from a request
    assert signin.open_settings("") is False and len(calls) == 1
    monkeypatch.setattr(signin.sys, "platform", "linux")
    assert signin.open_settings("full_disk_access") is False


def test_blocked_signin_offers_full_disk_access(monkeypatch):
    from o3in import signin
    monkeypatch.setattr(signin, "macos_blocked", lambda b: True)
    monkeypatch.setattr(signin, "host_app", lambda: "O3in")
    r = signin.check("instagram", "brave").to_dict()
    assert r["status"] == "error" and r["fix"] == "full_disk_access"
    assert "remove it with −, and add it again" in r["message"]


def test_update_versions_and_files():
    from o3in import update
    assert update.parse_version("v0.1.10") == (0, 1, 10) and update.parse_version("beta") == ()
    assert update.newer("0.1.10", "0.1.9") and not update.newer("0.1.3", "0.1.3") and not update.newer("x", "0.1.0")
    assert update.asset_name("mac_app", "arm64") == "O3in-macOS-AppleSilicon.dmg"
    assert update.asset_name("mac_app", "x86_64") == "O3in-macOS-Intel.dmg"
    assert update.asset_name("windows_installer") == "O3in-Windows-Setup.exe"
    assert update.asset_name("linux_folder", "x86_64") == "O3in-Linux-x64.tar.gz"
    assert update.asset_name(None) is None  # running from source: no self-update
    sums = "a" * 64 + "  O3in-Linux-x64.tar.gz\n" + "b" * 64 + " *O3in-Windows-Setup.exe\n"
    assert update.published_sha256(sums, "O3in-Windows-Setup.exe") == "b" * 64
    assert update.published_sha256(sums, "O3in-macOS-Intel.dmg") is None


def _release(version, names=("O3in-Linux-x64.tar.gz", "SHA256SUMS.txt")):
    from o3in import update
    return {"version": version, "page": update.RELEASES_PAGE,
            "assets": {n: {"name": n, "size": 1000, "browser_download_url": update.DOWNLOAD_PREFIX + "v" + version + "/" + n}
                       for n in names}}


def test_update_check_offers_newer_release_only(monkeypatch):
    from o3in import update
    u = update.Updater()
    u.kind = "linux_folder"
    monkeypatch.setattr(update.platform, "machine", lambda: "x86_64")
    monkeypatch.setattr(update, "latest_release", lambda: _release("99.0.0"))
    s = u.check(force=True)
    assert s["status"] == "available" and s["latest"] == "99.0.0" and s["can_install"] and s["size"] == 1000
    monkeypatch.setattr(update, "latest_release", lambda: _release(update.__version__))
    assert u.check(force=True)["status"] == "current"
    # a release without checksums is never installed automatically
    monkeypatch.setattr(update, "latest_release", lambda: _release("99.0.0", ("O3in-Linux-x64.tar.gz",)))
    assert u.check(force=True)["can_install"] is False
    # an unscheduled check respects the switch
    off = update.Updater(enabled=lambda: False)
    assert off.check()["status"] == "idle"


def test_update_rejects_a_download_that_fails_its_checksum(tmp_path, monkeypatch):
    import io
    from o3in import update
    u = update.Updater()

    class Resp(io.BytesIO):
        headers = {"Content-Length": "5"}
        def __enter__(self): return self
        def __exit__(self, *a): self.close()

    monkeypatch.setattr(update, "_open", lambda url, timeout=30: Resp(b"hello"))
    with pytest.raises(RuntimeError, match="checksum"):
        u._download(update.DOWNLOAD_PREFIX + "x", tmp_path / "f", "0" * 64)
    assert not (tmp_path / "f").exists()
    import hashlib
    u._download(update.DOWNLOAD_PREFIX + "x", tmp_path / "f", hashlib.sha256(b"hello").hexdigest())
    assert (tmp_path / "f").read_bytes() == b"hello" and u.state["progress"] == 100


def test_update_only_fetches_https():
    from o3in import update
    with pytest.raises(ValueError):
        update._open("http://example.com/O3in.dmg")


@pytest.mark.skipif(os.name == "nt", reason="the swap helper for macOS/Linux is a shell script")
def test_update_swap_script_replaces_the_app_after_it_quits(tmp_path):
    import subprocess, sys, time
    from o3in import update
    app, new, staging = tmp_path / "O3in.app", tmp_path / "stage" / "O3in.app", tmp_path / "stage"
    app.mkdir(); (app / "v").write_text("old", "utf-8")
    new.mkdir(parents=True); (new / "v").write_text("new", "utf-8")
    old_app = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(1)"])
    script = tmp_path / "swap.sh"
    script.write_text(update._SWAP_SH.format(pid=old_app.pid, start=f'touch "{tmp_path}/started"'), "utf-8")
    helper = subprocess.Popen(["/bin/sh", str(script), str(app), str(new), str(staging)])
    old_app.wait()  # O3in quits (and is reaped, as the system does for the real app)
    assert helper.wait(timeout=30) == 0
    assert (app / "v").read_text("utf-8") == "new" and (tmp_path / "started").exists()
    assert not staging.exists() and not (tmp_path / "O3in.app.old").exists()


def test_refused_signed_in_download_retries_as_public(tmp_path):
    from o3in.adapters.base import AdapterError, DownloadRequest, MediaItem, PostInfo
    from o3in.adapters.ytdlp import PUBLIC_COPY_NOTE, YtDlpAdapter
    from o3in.quality import MediaFormat
    post = PostInfo(url="https://www.youtube.com/watch?v=x", platform="youtube", id="x", adapter="yt-dlp",
                    items=[MediaItem(index=0, kind="video", formats=[MediaFormat(id="571", vcodec="av01", acodec="none")])])
    sel = select(post.items[0].formats + [MediaFormat(id="251", vcodec="none", acodec="opus")], Preferences())
    req = DownloadRequest(post=post, selections={0: sel}, dest_dir=tmp_path, basename="x")
    ad = YtDlpAdapter(lambda p: "brave")
    seen = []

    def fake(r, progress, anon):
        seen.append(anon)
        if not anon:
            raise AdapterError("[youtube] x: Sign in to confirm you’re not a bot. Use --cookies-from-browser")
        return [tmp_path / "x.mkv"]
    ad._download = fake
    assert ad.download(req) == [tmp_path / "x.mkv"] and seen == [False, True]
    assert PUBLIC_COPY_NOTE in sel.notes

    # a real problem (not a refused sign-in) is reported, not retried
    seen.clear()
    ad._download = lambda r, p, anon: seen.append(anon) or (_ for _ in ()).throw(AdapterError("No space left on device"))
    with pytest.raises(AdapterError, match="space"):
        ad.download(req)
    assert seen == [False]

    # without sign-in nothing changes
    anon_ad = YtDlpAdapter(lambda p: None)
    anon_ad._download = lambda r, p, anon: (_ for _ in ()).throw(AdapterError("Sign in to confirm you’re not a bot"))
    with pytest.raises(AdapterError):
        anon_ad.download(req)


def test_youtube_bot_check_is_not_a_signin_problem():
    from o3in import access
    assert access.classify("ERROR: [youtube] x: Sign in to confirm you’re not a bot.") == "rate_limited"
    assert access.classify("Sign in to confirm your age") == "age_restricted"
    assert access.classify("Private video. Sign in if you've been granted access") == "private"


def test_yt_dlp_runs_youtube_javascript_with_deno_only_locally(monkeypatch):
    from o3in import runtime
    from o3in.adapters.ytdlp import YtDlpAdapter
    monkeypatch.setattr(runtime, "deno_path", lambda: "/app/bin/deno")
    opts = YtDlpAdapter()._base_opts("youtube")
    assert opts["js_runtimes"] == {"deno": {"path": "/app/bin/deno"}}
    assert opts["remote_components"] == []  # never download JavaScript at run time
    monkeypatch.setattr(runtime, "deno_path", lambda: None)
    assert YtDlpAdapter()._base_opts("youtube")["js_runtimes"] == {"deno": {}}


def test_deno_checksum_formats():
    import importlib.util
    spec = importlib.util.spec_from_file_location("fetch_ffmpeg", Path(__file__).parent.parent / "scripts" / "fetch_ffmpeg.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    # macOS and Linux: "<hash>  <file>".
    unix = "e890975bc254980 7bbcc0b584ffafda72cc7c93349dd99c80483dd784f6c4609".replace(" ", "") + "  deno-x86_64-unknown-linux-gnu.zip\n"
    assert mod.sha256_from(unix) == "e890975bc2549807bbcc0b584ffafda72cc7c93349dd99c80483dd784f6c4609"
    # Windows: a PowerShell Get-FileHash table, uppercase, CRLF.
    win = (Path(__file__).parent / "data" / "deno-windows.sha256sum").read_text("utf-8")
    assert mod.sha256_from(win) == "cba84b26e0df5ae7f74fc66b86a95b866872a86292ebd84fa1e959927edd93bf"
    with pytest.raises(SystemExit):
        mod.sha256_from("Algorithm : SHA256\n")


# ----------------------------------------------------- choosing items of a post
def _carousel():
    return PostInfo(url="https://www.instagram.com/p/x/", platform="instagram", id="x", adapter="gallery-dl",
                    items=[MediaItem(0, "image", image_url="a"), MediaItem(1, "video", [V("file1", 1080)]),
                           MediaItem(2, "image", image_url="c"), MediaItem(3, "image", image_url="d")])


def test_parse_items():
    from o3in.quality import parse_items
    assert parse_items("1,3,5-7") == [0, 2, 4, 5, 6]
    assert parse_items(" 2 , 2,1 ") == [0, 1]
    assert parse_items([3, 0, 3]) == [0, 3]
    for bad in ("", "0", "a", "3-1", "1-x", [], [-1], [True], ["1"], 5):
        with pytest.raises(ValueError):
            parse_items(bad)
    assert Preferences.from_dict({"mode": "original"}).items is None
    assert Preferences.from_dict({"mode": "original", "items": [2, 0]}).items == [0, 2]
    with pytest.raises(ValueError):
        Preferences.from_dict({"items": []})


def test_plan_and_files_follow_chosen_items(tmp_path):
    from o3in.config import Config
    eng = Engine(Config(download_dir=str(tmp_path)))
    post = _carousel()
    sel, _ = eng.plan(post, Preferences(items=[0, 2]))
    assert sel == {}  # the video wasn't chosen
    assert eng._chosen_files(post, Preferences(items=[0, 2]), sel) == [0, 2]
    sel, _ = eng.plan(post, Preferences(items=[1, 3]))
    assert list(sel) == [1]
    assert eng._chosen_files(post, Preferences(items=[1, 3]), sel) == [1, 3]
    assert eng._chosen_files(post, Preferences(), sel) is None  # no choice: everything, as before
    with pytest.raises(EngineError, match="chosen items have no images"):
        eng.plan(post, Preferences(mode=Mode.IMAGES_ONLY, items=[1]))
    with pytest.raises(EngineError, match="at least one"):
        eng.plan(post, Preferences(items=[9]))


def test_summary_marks_items_left_out():
    s = selection_summary(_carousel(), Preferences(items=[1]))
    assert [i["included"] for i in s["items"]] == [False, True, False, False]
    assert s["items"][0]["skipped"] and s["ok"]


def test_gallerydl_downloads_only_chosen_files(tmp_path):
    import subprocess
    from o3in.adapters.base import DownloadRequest
    from o3in.adapters.gallerydl import GalleryDlAdapter
    ad, calls = GalleryDlAdapter(lambda p: None), []
    ad._run = lambda args, **k: calls.append(args) or subprocess.CompletedProcess(args, 0, "", "")
    req = DownloadRequest(post=_carousel(), selections={}, dest_dir=tmp_path, basename="x", items=[0, 2, 3])
    ad.download(req)
    assert calls[-1][calls[-1].index("--range") + 1] == "1,3,4"
    req.items = None
    ad.download(req)
    assert "--range" not in calls[-1]


def test_update_waits_for_running_downloads_then_restarts(tmp_path, monkeypatch):
    import io, threading, time
    from o3in import update
    running, quit_called = [2], threading.Event()
    u = update.Updater(busy=lambda: running[0], quit_app=quit_called.set)
    u.kind = "linux_folder"
    monkeypatch.setattr(update.platform, "machine", lambda: "x86_64")
    monkeypatch.setattr(update, "latest_release", lambda: _release("99.0.0"))
    u.check(force=True)
    name = "O3in-Linux-x64.tar.gz"

    class Resp(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *a): self.close()
    monkeypatch.setattr(update, "_open", lambda url, timeout=30: Resp(("a" * 64 + "  " + name).encode()))
    monkeypatch.setattr(u, "_download", lambda url, dest, sha: None)
    launched = []
    monkeypatch.setitem(update.PREPARE, "linux_folder", lambda f, w, v: lambda: launched.append(v))
    import types
    monkeypatch.setattr(update, "time", types.SimpleNamespace(sleep=lambda s: None, time=time.time))

    u.start_install()
    for _ in range(100):
        if u.state["status"] == "waiting":
            break
        time.sleep(0.02)
    assert u.state["status"] == "waiting" and u.state["waiting"] == 2 and not launched
    running[0] = 0  # the downloads finish
    assert quit_called.wait(5) and launched == ["99.0.0"]

    # "Restart now" doesn't wait
    running[0], quit_called2 = 1, threading.Event()
    u2 = update.Updater(busy=lambda: running[0], quit_app=quit_called2.set)
    u2.kind, u2._release = "linux_folder", u._release
    u2._set(status="available", can_install=True)
    monkeypatch.setattr(u2, "_download", lambda url, dest, sha: None)
    u2.start_install()
    u2.restart_now()
    assert quit_called2.wait(5)


def test_update_offers_the_file_when_it_cannot_replace_itself(monkeypatch):
    from o3in import update
    u = update.Updater()
    u.kind = "linux_folder"
    monkeypatch.setattr(update.platform, "machine", lambda: "x86_64")
    monkeypatch.setattr(update, "latest_release", lambda: _release("99.0.0"))
    monkeypatch.setattr(update, "blocked_reason", lambda kind: "O3in doesn't have permission to replace itself in /opt.")
    s = u.check(force=True)
    assert not s["can_install"] and "permission" in s["blocked"]
    assert s["download_url"].endswith("/O3in-Linux-x64.tar.gz")
    assert u.seen()["updated_from"] is None


def test_mac_app_outside_applications_cannot_update_itself():
    from o3in import update
    exe = Path("/private/var/folders/x/AppTranslocation/ABC/d/O3in.app/Contents/MacOS/O3in")
    assert "Applications folder" in update.blocked_reason("mac_app", exe)
    assert "Applications folder" in update.blocked_reason("mac_app", Path("/Volumes/O3in/O3in.app/Contents/MacOS/O3in"))
    assert update.blocked_reason("windows_installer") is None and update.blocked_reason(None) is None


def test_windows_and_linux_copies_in_a_temporary_folder_cannot_update_themselves(tmp_path):
    from o3in import update
    temp = tmp_path / "Temp"
    zipped = temp / "Temp1_O3in-Windows-Portable.zip" / "O3in" / "O3in.exe"
    assert "Unzip O3in" in update.blocked_reason("windows_portable", zipped, str(temp))
    assert "install.sh" in update.blocked_reason("linux_folder", temp / "o3in" / "o3in", str(temp))
    home = tmp_path / "home" / ".local" / "share" / "o3in"
    home.mkdir(parents=True)
    assert update.blocked_reason("linux_folder", home / "o3in", str(temp)) is None
    assert update.blocked_reason("windows_portable", home / "O3in.exe", str(temp)) is None


# ------------------------------------------------------- where downloads go
def test_old_default_settings_move_to_the_new_ones(tmp_path, monkeypatch):
    import json
    from o3in import config
    monkeypatch.setenv("O3IN_HOME", str(tmp_path))
    (tmp_path / "config.json").write_text(json.dumps({
        "download_dir": str(Path.home() / "Downloads" / "O3in"), "folder_template": "{platform}/{uploader}",
        "write_metadata": True, "signin": {"instagram": "brave"}}), "utf-8")
    c = config.Config.load()
    assert c.download_dir == str(Path.home() / "Downloads") and c.folder_template == ""
    assert c.write_metadata is False and c.signin == {"instagram": "brave"}
    # a folder the person chose is kept
    (tmp_path / "config.json").write_text(json.dumps({"download_dir": "/media/films", "folder_template": "{platform}"}), "utf-8")
    c = config.Config.load()
    assert c.download_dir == "/media/films" and c.folder_template == "{platform}"
    # new settings aren't migrated again
    (tmp_path / "config.json").write_text(json.dumps({"write_metadata": True, "settings_version": 2}), "utf-8")
    assert config.Config.load().write_metadata is True


def test_videos_are_saved_without_a_separate_cover_image(tmp_path, monkeypatch):
    import json
    from o3in import config
    assert config.Config().write_thumbnail is False
    monkeypatch.setenv("O3IN_HOME", str(tmp_path))
    # older versions saved the cover image beside every video; that default is replaced
    (tmp_path / "config.json").write_text(json.dumps({"write_thumbnail": True, "settings_version": 2}), "utf-8")
    c = config.Config.load()
    assert c.write_thumbnail is False and c.settings_version == config.SETTINGS_VERSION
    # someone who turns it on again (o3in config --set write_thumbnail=true) keeps it
    (tmp_path / "config.json").write_text(json.dumps({"write_thumbnail": True, "settings_version": 3}), "utf-8")
    assert config.Config.load().write_thumbnail is True
    # "Complete post" still saves everything, cover image included
    eng = Engine(config.Config(download_dir=str(tmp_path)))
    seen = {}
    class Fake:
        def download(self, req, progress=None):
            seen["thumb"] = req.write_thumbnail
            return []
    post = PostInfo(url="u", platform="youtube", id="v", title="t", adapter="fake",
                    items=[MediaItem(index=0, kind="video", formats=[V("v", 1080), A("a")])])
    eng.adapters["fake"] = Fake()
    for mode, want in ((Mode.ORIGINAL, False), (Mode.COMPLETE_POST, True)):
        try:
            eng.download(post, Preferences(mode=mode))
        except Exception:
            pass
        assert seen.pop("thumb") is want


def test_downloads_go_straight_into_the_chosen_folder(tmp_path):
    from o3in.config import SORT_BY_SITE, Config
    eng = Engine(Config(download_dir=str(tmp_path)))
    post = PostInfo(url="u", platform="instagram", id="abc", title="Hi", uploader="someone")
    assert eng._paths(post)[0] == tmp_path
    assert eng._paths(post, str(tmp_path / "other"))[0] == tmp_path / "other"
    eng.config.folder_template = SORT_BY_SITE
    assert eng._paths(post)[0] == tmp_path / "instagram" / "someone"


def test_use_folder_checks_and_saves(tmp_path, monkeypatch):
    from o3in.config import Config
    from o3in.web import show_path, use_folder
    monkeypatch.setenv("O3IN_HOME", str(tmp_path / "cfg"))
    c = Config()
    assert use_folder(c, str(tmp_path / "new" / "place")) == str((tmp_path / "new" / "place").resolve())
    assert (tmp_path / "new" / "place").is_dir() and Config.load().download_dir == c.download_dir
    for bad in ("", "relative/path"):
        with pytest.raises(ValueError):
            use_folder(c, bad)
    (tmp_path / "file").write_text("x", "utf-8")
    with pytest.raises(ValueError):
        use_folder(c, str(tmp_path / "file"))
    assert show_path(Path.home() / "Downloads") == str(Path("~") / "Downloads")


def test_queue_keeps_the_folder_chosen_when_added(tmp_path):
    from o3in.config import Config
    from o3in.queue import DownloadQueue
    eng = Engine(Config(download_dir=str(tmp_path / "a")))
    q = DownloadQueue(eng)
    q.pause()
    job = q.add("https://example.com/x")
    eng.config.download_dir = str(tmp_path / "b")
    assert job.folder == str(tmp_path / "a") and job.to_dict()["folder"] == job.folder
    q.cancel(job.id); q.resume(); q.shutdown()


def test_reveal_opens_the_file_manager_for_existing_files_only(tmp_path, monkeypatch):
    from o3in import web
    seen = []
    monkeypatch.setattr(web.subprocess, "Popen", lambda cmd, **kw: seen.append(cmd))
    f = tmp_path / "clip.mp4"
    f.write_bytes(b"x")
    web.reveal(f)
    assert seen and str(f) in " ".join(seen[-1]) or str(tmp_path) in " ".join(seen[-1])
    with pytest.raises(ValueError):
        web.reveal(tmp_path / "gone.mp4")


def test_page_takes_the_look_of_this_system():
    from o3in import web
    assert web.native_look() in ("mac", "win", "linux")
    html = (Path(web.__file__).parent / "index.html").read_text("utf-8")
    assert 'data-os="__O3IN_OS__"' in html
    for look in ("mac", "win", "linux"):
        assert f"[data-os={look}]" in html


def test_progress_covers_the_whole_download_and_never_goes_back():
    from o3in.queue import Job
    j = Job(1, "u", Preferences())
    pct = lambda: j.to_dict()["percent"]
    j.progress({"status": "planned", "expected_bytes": 1000})
    j.progress({"status": "downloading", "downloaded_bytes": 450, "total_bytes": 900, "speed": 100})
    assert pct() == 45.0 and abs(j.eta - 5.5) < 0.01  # 550 bytes left at 100 a second
    j.progress({"status": "finished"})                   # the video is done; the sound starts
    j.progress({"status": "downloading", "downloaded_bytes": 0, "total_bytes": 100})
    assert pct() == 90.0                                  # not back to 0%
    j.progress({"status": "downloading", "downloaded_bytes": 50, "total_bytes_estimate": 100})
    assert pct() == 95.0
    j.progress({"status": "downloading", "downloaded_bytes": 40, "total_bytes_estimate": 400})  # estimate grew
    assert pct() == 95.0                                  # held, not dropped
    j.status = "done"
    assert pct() == 100.0


def test_progress_without_a_known_size_still_only_moves_forward():
    from o3in.queue import Job
    j = Job(1, "u", Preferences())
    j.progress({"status": "planned", "expected_bytes": None})
    assert j.to_dict()["percent"] is None                  # unknown: the window shows a moving bar
    j.progress({"status": "downloading", "downloaded_bytes": 80, "total_bytes": 100})
    j.progress({"status": "finished"})
    j.progress({"status": "downloading", "downloaded_bytes": 10, "total_bytes": 100})
    assert j.to_dict()["percent"] is None                  # a second file of unknown size: no jumping back to 10%
    j.reset_progress()
    assert j.to_dict()["percent"] is None


def test_saved_downloads_leave_the_queue(monkeypatch):
    from o3in import queue as qmod
    clock = [1000.0]
    monkeypatch.setattr(qmod.time, "monotonic", lambda: clock[0])
    q = qmod.DownloadQueue.__new__(qmod.DownloadQueue)
    q._lock, q.forget_after = qmod.threading.Lock(), qmod.FORGET_AFTER
    done, failed, running = (qmod.Job(i, "u", Preferences()) for i in (1, 2, 3))
    done.status, done.ended = "done", clock[0]
    failed.status, running.status = "failed", "downloading"
    q._jobs = {1: done, 2: failed, 3: running}
    assert [j.id for j in q.jobs()] == [1, 2, 3]        # still shown just after saving
    clock[0] += qmod.FORGET_AFTER
    assert [j.id for j in q.jobs()] == [2, 3]           # then forgotten; a failure stays to explain itself


# ------------------------------------------------------------------ Android
def test_android_bridge_keeps_nothing_and_joins_with_the_phones_muxer(tmp_path, monkeypatch):
    import json
    from o3in import android, merge, quality
    monkeypatch.setattr(merge, "MUXER", None)
    monkeypatch.setattr(quality, "_CONTAINER_SUPPORT", dict(quality._CONTAINER_SUPPORT))
    monkeypatch.setattr(quality, "_MUX_LIMITED", False)
    monkeypatch.setattr(android, "_state", {})
    (tmp_path / "work").mkdir(); (tmp_path / "work" / "old-leftover").write_text("x", "utf-8")
    joined = []

    class Muxer:
        def merge(self, v, a, out, container):
            joined.append(container); Path(out).write_bytes(b"joined"); return None
        def extract_audio(self, src, out):
            return "no audio track"
    android.start(str(tmp_path / "work"), Muxer())
    assert not (tmp_path / "work" / "old-leftover").exists()          # nothing from last time
    cfg = android._state["engine"].config
    assert not (cfg.write_metadata or cfg.write_subtitles or cfg.write_thumbnail or cfg.signin)
    assert json.loads(android.links("see https://youtu.be/abc and https://youtu.be/abc")) == ["https://youtu.be/abc"]
    assert json.loads(android.analyse("not a link"))["reason"] == "invalid_url"
    # the phone's muxer joins video and sound; its "no" keeps the streams separate
    v, a = tmp_path / "v.webm", tmp_path / "a.webm"
    v.write_bytes(b"v"); a.write_bytes(b"a")
    assert merge.merge_lossless(v, a, tmp_path / "out.webm", "webm").read_bytes() == b"joined" and joined == ["webm"]
    with pytest.raises(merge.MergeError):
        merge.extract_audio_lossless(v, tmp_path / "out.m4a")
    assert not (tmp_path / "out.joining.m4a").exists()
    # only folders inside the work folder can be removed
    job = tmp_path / "work" / "job-1"; job.mkdir()
    android.release(str(job)); android.release(str(tmp_path))
    assert not job.exists() and tmp_path.exists()


def test_android_saves_one_mp4_and_offers_only_qualities(monkeypatch):
    import json
    from o3in import android, quality
    monkeypatch.setattr(quality, "_CONTAINER_SUPPORT", dict(quality._CONTAINER_SUPPORT))
    monkeypatch.setattr(quality, "_MUX_LIMITED", False)
    quality.limit_containers(quality.ANDROID_CONTAINERS)
    fmts = [V("av1", 2160, "av01.0.12M.08", tbr=9000, size=900), V("vp9", 1440, "vp09.00.50.08", size=500),
            V("h264-1080", 1080, size=300), V("h264-720", 720, size=150),
            A("opus", "opus", abr=160), A("aac", abr=128, size=10)]
    s = select(fmts, Preferences())
    assert (s.video.id, s.audio.id, s.container) == ("h264-1080", "aac", "mp4")  # MP4 only
    assert select(fmts, Preferences(max_height=720)).video.id == "h264-720"
    post = PostInfo(url="u", platform="youtube", id="v", title="Clip",
                    items=[MediaItem(index=0, kind="video", formats=fmts)])
    monkeypatch.setattr(android, "_posts", {"u": post})
    q = android._qualities(post)
    assert [(x["height"], x["label"]) for x in q] == [(0, "Best"), (1080, "1080p Full HD"), (720, "720p")]
    assert q[0]["bytes"] == 310 and q[2]["bytes"] == 160


def test_android_signin_keeps_only_that_sites_cookies_and_signs_out_cleanly(tmp_path):
    import json
    from o3in import android, signin
    from o3in.engine import EngineError

    class Muxer:
        def merge(self, *a): return None
        def extract_audio(self, *a): return None

    android.start(str(tmp_path / "work"), Muxer())
    sites = {s["id"]: s for s in json.loads(android.platforms())}
    assert sites["instagram"]["home"].startswith("https://") and not sites["instagram"]["signed_in"]

    # Without a sign-in, a private post points to Sign-ins.
    err = android._error(EngineError("x", "login_required", platform="instagram"))
    assert err["needs_signin"] and "Sign-ins" in err["error"]

    ok = json.loads(android.set_signin("instagram", json.dumps(
        {"instagram.com": "csrftoken=a; sessionid=s", "example.com": "other=1"})))
    assert ok["ok"] and json.loads(android.platforms())[0]["signed_in"]
    assert {c.name for c in signin.platform_cookies("instagram", signin.APP)} == {"csrftoken", "sessionid"}
    cookie_file = tmp_path / "work" / "signin-instagram.txt"
    assert "example.com" not in cookie_file.read_text()
    if os.name == "posix":  # Android and every system with file permissions; Windows has none to set
        assert oct(cookie_file.stat().st_mode & 0o777) == "0o600"

    # A page left before signing in is not a sign-in.
    assert not json.loads(android.set_signin("x", json.dumps({"x.com": "guest_id=1"})))["ok"]
    assert "x" not in android._state["engine"].config.signin

    assert json.loads(android.set_signin("instagram", None))["ok"]
    assert not cookie_file.exists() and signin.platform_cookies("instagram", signin.APP) == []
    assert "instagram" not in android._state["engine"].config.signin


def test_android_sizes_and_pictures_have_fallbacks():
    from types import SimpleNamespace
    from o3in import android
    post = SimpleNamespace(duration=10, items=[SimpleNamespace(index=0)])
    known = {"items": [{"index": 0, "video": {"filesize": 500}, "audio": {"filesize": 100}}], "estimated_bytes": 600}
    assert android._size(post, known) == 600
    # The site gives the sound's size only: the video's comes from its bitrate (kbit/s × seconds).
    partial = {"items": [{"index": 0, "video": {"filesize": None, "tbr": 80}, "audio": {"filesize": 100}}],
               "estimated_bytes": 100, "estimate_partial": True}
    assert android._size(post, partial) == 80 * 125 * 10 + 100
    partial["items"][0]["video"]["tbr"] = None
    assert android._size(post, partial) is None
    assert android._thumbs(["https://i.ytimg.com/vi_webp/abc-_1/maxresdefault.webp"])[-1] == \
        "https://i.ytimg.com/vi/abc-_1/hqdefault.jpg"


def _facebook(with_sound_file=True):
    """Facebook as yt-dlp reports it now: undescribed 'sd'/'hd' files and separate VP9 video."""
    from o3in.quality import from_ytdlp
    raw = [{"format_id": "sd", "ext": "mp4", "protocol": "https"},
           {"format_id": "hd", "ext": "mp4", "protocol": "https"},
           {"format_id": "720v", "ext": "mp4", "vcodec": "vp09.00.30.08", "acodec": "none", "height": 720, "tbr": 1300},
           {"format_id": "1080v", "ext": "mp4", "vcodec": "vp09.00.40.08", "acodec": "none", "height": 1080, "tbr": 1900}]
    if with_sound_file:
        raw.append({"format_id": "aud", "ext": "m4a", "vcodec": "none", "acodec": "mp4a.40.5", "abr": 48})
    return [from_ytdlp(f) for f in raw]


def test_facebook_plain_files_count_as_video_with_sound():
    fmts = _facebook()
    hd = next(f for f in fmts if f.id == "hd")
    assert hd.has_video and hd.has_audio
    # Desktop: the best picture, joined with the sound.
    s = select(fmts, Preferences())
    assert (s.video.id, s.audio.id) == ("1080v", "aud")
    # A reel with no separate sound: the finished file, never a silent video; the better of the two.
    s = select(_facebook(with_sound_file=False), Preferences())
    assert s.video.id == "hd" and s.audio is None and s.container == "mp4"


def test_android_never_saves_facebook_video_without_its_sound(monkeypatch):
    from o3in import quality
    monkeypatch.setattr(quality, "_CONTAINER_SUPPORT", dict(quality._CONTAINER_SUPPORT))
    monkeypatch.setattr(quality, "_MUX_LIMITED", False)
    quality.limit_containers(quality.ANDROID_CONTAINERS)
    # The phone can't put VP9 in its MP4, so it takes Facebook's finished MP4, which has the sound.
    for with_sound in (True, False):
        s = select(_facebook(with_sound), Preferences())
        assert s.video.id == "hd" and s.audio is None and s.container == "mp4"


def test_when_joining_fails_the_version_with_sound_is_saved_instead(tmp_path, monkeypatch):
    from o3in import merge
    from o3in.adapters.base import DownloadRequest, MediaItem, PostInfo
    from o3in.adapters.ytdlp import YtDlpAdapter
    fmts = _facebook()
    post = PostInfo(url="https://www.facebook.com/x/videos/1/", platform="facebook", id="1", adapter="yt-dlp",
                    items=[MediaItem(index=0, kind="video", formats=fmts)])
    sel = select(fmts, Preferences())
    assert sel.needs_merge
    ad = YtDlpAdapter(lambda p: None)

    def fetch(url, platform, fmt_id, tmpl, item_no, progress, info=None, anonymous=False):
        p = Path(tmpl.replace("%(format_id)s", fmt_id).replace("%(ext)s", "mp4"))
        p.write_bytes(fmt_id.encode())
        return p
    monkeypatch.setattr(ad, "_fetch", fetch)
    monkeypatch.setattr(merge, "MUXER", type("Phone", (), {"merge": lambda *a: "Android can't join VP9 into MP4"})())
    out = ad._download(DownloadRequest(post=post, selections={0: sel}, dest_dir=tmp_path, basename="x"), None, True)
    # One file, Facebook's finished "hd" with its sound; no silent video and no stray sound file.
    assert [p.name for p in out] == ["x.mp4"] and out[0].read_bytes() == b"hd"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["x.mp4"]
    assert any("already has its sound" in n for n in sel.notes)

    # A site with no such version keeps the two files, as before.
    post.items[0].formats = [f for f in fmts if not f.is_muxed]
    for p in tmp_path.iterdir():
        p.unlink()
    out = ad._download(DownloadRequest(post=post, selections={0: select(post.items[0].formats, Preferences())},
                                       dest_dir=tmp_path, basename="x"), None, True)
    assert sorted(p.name for p in out) == ["x.audio.mp4", "x.video.mp4"]


def test_android_joins_h264_with_aac_like_reddit_and_x(monkeypatch):
    """Reddit (sign-in only, so not testable live) and X send H.264 video and AAC sound apart."""
    from o3in import quality
    from o3in.quality import from_ytdlp
    monkeypatch.setattr(quality, "_MUX_LIMITED", False)
    quality.limit_containers(quality.ANDROID_CONTAINERS)
    raw = [{"format_id": "hls-720", "ext": "mp4", "vcodec": "avc1.4d401f", "acodec": "none", "height": 720, "protocol": "m3u8_native"},
           {"format_id": "dash-1080", "ext": "mp4", "vcodec": "avc1.4d4028", "acodec": "none", "height": 1080},
           {"format_id": "dash-audio", "ext": "m4a", "vcodec": "none", "acodec": "mp4a.40.2", "abr": 128},
           {"format_id": "fallback", "ext": "mp4", "vcodec": "h264", "acodec": "none", "height": 1080}]
    s = select([from_ytdlp(f) for f in raw], Preferences())
    assert s.video.height == 1080 and s.audio.id == "dash-audio" and s.container == "mp4"


def test_old_threads_sign_in_setting_is_dropped():
    from o3in.config import _migrate
    assert _migrate({"settings_version": 3, "signin": {"threads": "chrome", "x": "chrome"}})["signin"] == {"x": "chrome"}


# ----------------------------------------------------------------- auto framing

def _video(w, h, content=(0.0, 0.0, 1.0, 1.0)):
    from o3in.reframe import Video
    return Video(Path("v.mp4"), w, h, 10.0, 30.0, "aac", content)


def test_framing_shapes_fit_the_picture_and_are_made_the_apps_size():
    from o3in import reframe
    wide = _video(1920, 1080)
    # A 9:16 slice of a 1080p video is 606 across: scaled up to the 1080x1920 the apps show.
    assert reframe.crop_size(wide, "9:16") == (606, 1080) and reframe.output_size(wide, "9:16") == (1080, 1920)
    assert reframe.output_size(_video(640, 360), "9:16") == (404, 718)  # never more than twice as big
    assert reframe.crop_size(wide, "1:1") == (1080, 1080) and reframe.crop_size(wide, "4:5") == (864, 1080)
    assert reframe.fits_already(wide, "16:9") and not reframe.fits_already(wide, "9:16")
    tall_4k = _video(2160, 3840)
    assert reframe.crop_size(tall_4k, "16:9") == (2160, 1214) and reframe.output_size(tall_4k, "16:9") == (1920, 1080)
    # A 4:3 film inside black bars: the shapes are cut from the picture, not the bars, and even a
    # 16:9 copy is worth making.
    barred = _video(1280, 720, (0.125, 0.0, 0.875, 1.0))
    assert reframe.crop_size(barred, "16:9") == (960, 540) and not reframe.fits_already(barred, "16:9")


def test_framing_glides_after_a_moving_face_holds_still_for_a_still_one_and_restarts_at_cuts():
    from o3in.reframe import Look, camera
    v = _video(1920, 1080)
    # Shot 1: a face walks from left to right. Shot 2 (a cut): a face sits still on the right.
    looks = [Look(i / 5, faces=[(0.1 + i * 0.02, 0.3, 0.06, 0.1)], cut=i == 0) for i in range(30)]
    looks += [Look(6 + i / 5, faces=[(0.8, 0.3, 0.06, 0.1)], cut=i == 0) for i in range(20)]
    path = camera(looks, v, "9:16")
    assert len(path) == 300 and path[0].t == 0 and path[180].t == 6.0  # 30 positions a second
    walk, still = path[:180], path[180:]
    xs = [s.x for s in walk]
    assert all(b >= a for a, b in zip(xs, xs[1:])) and xs[-1] - xs[0] > 500  # glides with the walk, never back
    steps = [b - a for a, b in zip(xs, xs[1:])]
    assert max(steps) < 20 and steps[0] <= 2                                  # smoothly, starting gently
    assert len({(s.x, s.y, s.w, s.h) for s in still}) == 1                    # holds still
    face_x = (0.8 + 0.03) * 1920
    assert still[0].x <= face_x <= still[0].x + still[0].w                    # with the face in the picture
    assert all(0 <= s.x <= 1920 - s.w and s.w % 2 == 0 for s in path)  # whole pixels, inside the picture


def test_framing_zooms_in_on_a_small_face_only_as_far_as_stays_sharp():
    from o3in.reframe import Look, camera, max_zoom
    looks = [Look(i / 5, faces=[(0.48, 0.3, 0.03, 0.05)], cut=i == 0) for i in range(20)]  # a far-away face
    big = _video(3840, 2160)
    zoomed = camera(looks, big, "9:16")[-1]
    # 1214x2160 shown at 1080x1920: zoom until the window is 80% of the output, still 9:16.
    assert round(max_zoom(big, "9:16"), 2) == 1.41 and (zoomed.w, zoomed.h) == (864, 1538)
    hd = _video(1920, 1080)
    assert camera(looks, hd, "9:16")[-1].h == 864  # 1080 / 1.25: the output (606x1080) is never blown up more
    near = [Look(i / 5, faces=[(0.4, 0.2, 0.15, 0.3)], cut=i == 0) for i in range(20)]
    close = camera(near, hd, "9:16")
    assert close[0].h == 1080 and close[-1].h == round(1080 / 1.06 / 2) * 2  # a close face: no zoom, only
    assert all(b.h <= a.h for a, b in zip(close, close[1:]))                 # a slow push in, never back


def test_framing_keeps_a_face_seen_only_once_out():
    from o3in.reframe import Look, _track
    looks = [Look(i / 5, faces=[(0.5, 0.3, 0.1, 0.1)] if i in (3, 4, 5) else [], cut=i == 0) for i in range(10)]
    looks[8].faces = [(0.05, 0.8, 0.05, 0.05)]  # a pattern mistaken for a face, once
    _track(looks)
    assert [bool(lk.faces) for lk in looks] == [False, False, False, True, True, True, False, False, False, False]


def test_framing_follows_each_face_and_fills_in_moments_it_was_missed():
    from o3in.reframe import Look, _track
    # Two people; the one on the left is missed in looks 2 and 3 (turned away), then found again.
    looks = [Look(i / 5, faces=[(0.6, 0.3, 0.1, 0.15)] + ([] if i in (2, 3) else [(0.2 + i * 0.01, 0.3, 0.1, 0.15)]),
                  cut=i == 0) for i in range(8)]
    looks += [Look(1.6 + i / 5, faces=[(0.21, 0.3, 0.1, 0.15)], cut=i == 0) for i in range(2)]  # a new shot: a new id
    _track(looks)
    right, left = looks[0].ids
    assert all(lk.ids[0] == right for lk in looks[:8]) and all(left in lk.ids for lk in looks[:8])
    filled = looks[2].faces[looks[2].ids.index(left)]
    assert abs(filled[0] - 0.22) < 0.005            # where it was, between where it was seen either side
    assert looks[8].ids[0] not in (right, left) and len(looks[8].ids) == 1
    assert all(len(lk.turns) == len(lk.faces) for lk in looks)


def test_framing_stays_on_the_main_face_and_leaves_room_where_it_looks():
    from o3in.reframe import Look, _main_face, _faces_target, _track
    # The main person is on screen throughout; someone else, far bigger, passes the camera briefly.
    looks = [Look(i / 5, faces=[(0.45, 0.3, 0.08, 0.12)], cut=i == 0) for i in range(15)]
    for i in (6, 7, 8):
        looks[i].faces.append((0.05, 0.1, 0.25, 0.4))
    _track(looks)
    main = _main_face(looks)
    assert main == looks[0].ids[0]
    x, _, _ = _faces_target(looks[7], 0.3, 1.0, 1.5, main)
    assert abs(x - 0.49) < 0.01                      # still on the main person, not the passer-by
    ahead = Look(0, faces=[(0.45, 0.3, 0.08, 0.12)], ids=[1], turns=[1.0])  # looking to the right
    behind = Look(0, faces=[(0.45, 0.3, 0.08, 0.12)], ids=[1], turns=[-1.0])
    assert _faces_target(ahead, 0.3, 1.0, 1.0, 1)[0] > 0.49 > _faces_target(behind, 0.3, 1.0, 1.0, 1)[0]


def test_framing_face_finder_is_the_bundled_neural_one():
    pytest.importorskip("cv2")
    from o3in import reframe
    import numpy as np
    assert reframe.FACE_MODEL.exists() and reframe.FACE_MODEL.stat().st_size > 200_000
    find = reframe._face_finder()
    assert find is not None and find.__name__ == "find"       # YuNet, not the old Haar finder
    assert find(np.zeros((360, 640, 3), dtype=np.uint8)) == []  # nothing in a black picture


def test_framing_follows_the_person_where_no_face_can_be_seen():
    from o3in.reframe import Look, _track, _main_face, _person_target, camera
    # A person walking to the right, face turned away (no faces found), in a wide picture.
    looks = [Look(i / 5, people=[(0.1 + i * 0.02, 0.2, 0.12, 0.7)], cut=i == 0) for i in range(30)]
    looks[10].people = []                                    # missed once: filled in
    looks[20].people.append((0.85, 0.5, 0.05, 0.1))          # someone small, once: dropped
    _track(looks)
    assert all(len(lk.people) == 1 for lk in looks) and len({lk.people_ids[0] for lk in looks}) == 1
    main = _main_face(looks, people=True)
    x, y, zoom = _person_target(looks[0], 0.3, 1.0, 1.5, main)
    assert abs(x - 0.16) < 1e-6 and abs(zoom - 0.85 / 0.7) < 1e-6 and y < 0.55  # on the person, filling 85%
    path = camera(looks, _video(1920, 1080), "9:16")
    assert path[-1].x > path[0].x + 400                      # the window walked with them


def test_framing_person_finder_is_bundled():
    pytest.importorskip("cv2")
    from o3in import reframe
    import numpy as np
    assert reframe.PERSON_MODEL.exists() and reframe.PERSON_MODEL.stat().st_size > 3_000_000
    find = reframe._person_finder()
    assert find is not None and find(np.zeros((360, 640, 3), dtype=np.uint8)) == ([], False)
    assert reframe.face_finder_name() == "YuNet faces, NanoDet people"


def test_framing_never_cuts_a_face_in_half():
    from o3in.reframe import _uncut

    def cut(x, size, spans):
        return [sp for sp in spans if sp[0] < x - size / 2 < sp[1] or sp[0] < x + size / 2 < sp[1]]
    # A 0.2-wide window aimed at 0.5 would cut the face at 0.3–0.42 in half; both can't fit, so it
    # moves the least to leave that one wholly out, keeping the followed face (0.45–0.55) in.
    spans = [(0.3, 0.42), (0.45, 0.55)]
    x = _uncut(0.47, 0.2, spans, (0.45, 0.55))
    assert not cut(x, 0.2, spans) and x - 0.1 <= 0.45 and x + 0.1 >= 0.55 and x - 0.1 >= 0.42
    # Room for both: they come in together instead.
    x = _uncut(0.5, 0.3, spans, (0.45, 0.55))
    assert not cut(x, 0.3, spans) and x - 0.15 <= 0.3


def test_framing_follows_whoever_is_active_without_flicking():
    from o3in.reframe import Look, _track, _leads
    # Two people far apart: the left one talks for 4 seconds, then the right one for 4 seconds.
    looks = []
    for i in range(40):
        talk_left = i < 20
        looks.append(Look(i / 5, faces=[(0.1, 0.3, 0.08, 0.12), (0.8, 0.3, 0.08, 0.12)], cut=i == 0,
                          acts=[8.0 if talk_left else 0.5, 0.5 if talk_left else 8.0]))
    looks[25].acts = [8.0, 0.5]  # one word from the left one: not enough to go back
    _track(looks)
    leads = _leads(looks)
    left, right = looks[0].ids
    assert leads[:20] == [left] * 20 and leads[-10:] == [right] * 10
    switches = sum(1 for a, b in zip(leads, leads[1:]) if a != b)
    assert switches == 1


def test_framing_leaves_room_ahead_of_a_moving_subject():
    from o3in.reframe import _room
    assert _room(0.0, 0.3, 0.3) > 0 > _room(0.0, -0.3, 0.3)  # going right: window ahead, on the right
    assert _room(0.0, 0.0, 0.3) == 0.0
    assert abs(_room(0.0, 5.0, 0.3)) == pytest.approx(0.15 * 0.3)  # never more than MOVE_ROOM


@pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="needs ffmpeg")
def test_framing_tells_the_camera_panning_from_the_subject_moving(tmp_path):
    import subprocess
    from o3in import reframe
    pytest.importorskip("cv2")
    src = tmp_path / "pan.mp4"
    # A detailed picture sliding left (the camera panning right), nothing moving by itself.
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=1280x360:d=3:r=25",
                    "-vf", "crop=640:360:x='t*100':y=0,format=yuv420p", "-c:v", "libx264", str(src)], check=True)
    v = reframe.probe(src)
    looks = reframe.look(v)
    pans = sorted(lk.pan[0] for lk in looks[1:])
    assert -0.04 < pans[len(pans) // 2] < -0.02  # the picture slides left: 100 px a second, 20 a look


def test_framing_two_leads_too_far_apart_are_never_half_in():
    from o3in.reframe import Look, camera
    v = _video(1920, 1080, (0.0, 0.128, 1.0, 0.872))
    # One at each edge: the camera follows one, the other is wholly out, never cut.
    apart = [Look(i / 5, faces=[(0.05, 0.25, 0.08, 0.2), (0.85, 0.25, 0.08, 0.2)], cut=i == 0) for i in range(15)]
    far = camera(apart, v, "9:16")
    for a, b in ((0.05 * 1920, 0.13 * 1920), (0.85 * 1920, 0.93 * 1920)):
        assert all((s.x <= a and s.x + s.w >= b) or s.x >= b or s.x + s.w <= a for s in far)
    assert all(abs(s.h / s.w - 16 / 9) < 0.02 for s in far)   # always the one vertical 9:16 window


def test_framing_a_big_person_beats_a_tiny_face_elsewhere():
    from o3in.reframe import Look, _bigger_person, _sure_enough
    lk = Look(0, faces=[(0.1, 0.4, 0.02, 0.04)], people=[(0.5, 0.05, 0.25, 0.9)], ids=[0], people_ids=[0])
    assert _bigger_person(lk, 0, 0)
    lk.faces = [(0.55, 0.1, 0.08, 0.15)]  # the face is that person's own
    assert not _bigger_person(lk, 0, 0)
    assert not _sure_enough(0.02, 0.8) and _sure_enough(0.02, 0.9)   # tiny faces: very sure only
    assert _sure_enough(0.2, 0.56) and not _sure_enough(0.06, 0.6)   # big close-ups: less sure is fine


def test_framing_finds_cuts_to_the_frame_and_not_at_fast_pans(tmp_path):
    import numpy as np
    from o3in.reframe import CUT_SIZE, Look, _cuts, _place_cuts
    w, h = CUT_SIZE
    rng = np.random.default_rng(1)
    scene_a = np.kron(rng.integers(0, 255, (h // 2, (w + 40) // 2)), np.ones((2, 2))).astype(np.uint8)
    scene_b = np.kron(rng.integers(0, 255, (h // 2, w // 2)), np.ones((2, 2))).astype(np.uint8)
    frames = [scene_a[:, 4 * i:4 * i + w] for i in range(10)]   # a whip-pan: 4 px a frame
    frames += [scene_b] * 15                                   # then a cut, at frame 10
    path = tmp_path / "every.gray"
    np.stack(frames).tofile(path)
    cuts = _cuts(path, 25.0)
    assert cuts == [0.4]
    looks = [Look(i / 5, cut=i in (0, 1, 3)) for i in range(5)]  # look 1 only seemed to be a cut
    _place_cuts(looks, cuts)
    assert [lk.cut for lk in looks] == [True, False, False, False, False] or [lk.cut for lk in looks][2]
    assert looks[2].cut and looks[2].cut_at == 0.4 and not looks[1].cut and not looks[3].cut


def test_framing_pans_smoothly_at_the_videos_own_frame_rate():
    from o3in.reframe import Look, Video, _limit, camera
    # Never faster than the limit, and still arriving.
    path = _limit([0.0] * 10 + [1.0] * 40, speed=0.5, dt=0.1)
    assert max(abs(b - a) for a, b in zip(path, path[1:])) <= 0.05 + 1e-9 and path[-1] == 1.0
    # A 60 fps video gets a place for each frame, moving a little each frame, never in steps.
    v = Video(Path("x.mp4"), 1920, 1080, 4.0, 60.0, "aac")
    looks = [Look(i / 5, faces=[(0.2 + 0.03 * i, 0.3, 0.06, 0.12)], cut=i == 0) for i in range(20)]
    moves = camera(looks, v, "9:16")
    assert len(moves) == 240
    xs = [m.x for m in moves]
    assert max(abs(b - a) for a, b in zip(xs, xs[1:])) <= 12   # a pan along, no jumps
    assert moves[-1].x <= 0.77 * 1920 and moves[-1].x + moves[-1].w >= 0.83 * 1920 - 1  # she's still in
    # A one-second shot: the camera still gets where it's going before the cut.
    short = [Look(i / 5, faces=[(0.7, 0.3, 0.06, 0.12)], cut=i == 0) for i in range(5)]
    first = camera(short, v, "9:16")
    assert abs((first[-1].x + first[-1].w / 2) / 1920 - 0.73) < 0.1


def test_framing_moves_are_written_for_ffmpeg():
    from o3in.reframe import Shot, _commands
    text = _commands([Shot(0.0, 0, 0, 606, 1080), Shot(0.033, 0, 0, 606, 1080), Shot(0.067, 4, 0, 606, 1080),
                      Shot(0.1, 4, 2, 540, 960)])
    assert text.splitlines() == ["0.000 crop w 606, crop h 1080, crop x 0, crop y 0;",  # everything at first
                                 "0.067 crop x 4;",                                      # then only what changes
                                 "0.100 crop w 540, crop h 960, crop y 2;"]


@pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="needs ffmpeg")
def test_framing_a_real_video_follows_the_moving_subject(tmp_path):
    import subprocess
    from o3in import reframe
    if reframe.missing():
        pytest.skip(reframe.missing())
    src = tmp_path / "box.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x223344:s=640x360:d=4:r=25",
                    "-f", "lavfi", "-i", "color=c=white:s=60x60:d=4:r=25", "-f", "lavfi", "-i", "sine=f=440:d=4",
                    "-filter_complex", "[0][1]overlay=x='40+t*120':y=150,format=yuv420p[v]", "-map", "[v]", "-map", "2",
                    "-c:v", "libx264", "-c:a", "aac", "-shortest", str(src)], check=True)
    v = reframe.probe(src)
    looks = reframe.look(v)
    path = reframe.camera(looks, v, "9:16")
    assert path[-1].x > path[0].x + 200  # the window moved right with the box
    seen = []
    made, notes = reframe.reframe(src, ["9:16", "16:9"], progress=seen.append)
    assert [m.name for m in made] == ["box (9x16).mp4"] and "already 16:9" in notes[-1]
    out = reframe.probe(made[0])
    assert (out.width, out.height, out.audio) == (404, 718, "aac") and seen == sorted(seen) and src.exists()


def test_queue_frames_saved_videos_and_files_on_this_computer(tmp_path, monkeypatch):
    from o3in import queue as q, reframe
    from o3in.engine import DownloadResult
    saved = tmp_path / "clip.mp4"
    saved.write_bytes(b"v")
    calls = []

    def fake_reframe(path, frames, progress=None, stage=None, **opts):
        stage("Listening for captions")
        calls.append((Path(path).name, frames, opts))
        progress(0.5)
        return [Path(path).with_name("clip (9x16).mp4")], ["a note"]
    monkeypatch.setattr(reframe, "reframe", fake_reframe)
    monkeypatch.setattr(reframe, "missing", lambda: None)

    class Eng:
        config = type("C", (), {"download_dir": str(tmp_path), "retries": 0, "concurrency": 1})()
        def analyse(self, url):
            return type("P", (), {"title": "Clip", "id": "1", "platform": "x", "thumbnails": []})()
        def download(self, post, prefs, progress, root=None):
            return DownloadResult(post, files=[saved, tmp_path / "clip.jpg"], notes=[])
    dq = q.DownloadQueue(Eng(), concurrency=1)
    a = dq.add("https://x.com/a/status/1", frames=["9:16", "nonsense"], frame_opts={"sound": "clean", "fit": "?"})
    b = dq.add_file(str(saved), ["1:1"], {"fit": "blur", "captions": 1})
    dq.wait()
    assert a.status == "done" and a.frames == ["9:16"] and a.files[-1].endswith("clip (9x16).mp4") and "a note" in a.notes
    assert b.status == "done" and b.to_dict()["local"] and b.title == "clip.mp4" and b.stage is None  # cleared when done
    assert calls == [("clip.mp4", ["9:16"], {"fit": "follow", "sound": "clean", "captions": False, "caption_language": "", "caption_letters": "native", "quality": "high"}),  # only videos
                     ("clip.mp4", ["1:1"], {"fit": "blur", "sound": "keep", "captions": True, "caption_language": "", "caption_letters": "native", "quality": "high"})]

    # A framing problem keeps the download and says why; for a file on this computer it fails the job.
    monkeypatch.setattr(reframe, "reframe", lambda *a, **k: (_ for _ in ()).throw(reframe.ReframeError("no picture")))
    c = dq.add("https://x.com/a/status/2", frames=["9:16"])
    d = dq.add_file(str(saved), ["9:16"])
    dq.wait()
    assert c.status == "done" and any("no picture" in n for n in c.notes)
    assert d.status == "failed" and d.error == "no picture"
    dq.shutdown()



def test_framing_sound_options_measure_then_change_loudness_steadily():
    from o3in.reframe import _audio_args
    v = _video(1920, 1080)
    assert _audio_args(v, "keep", None) == ["-map", "0:a:0", "-c:a", "copy"]
    m = {"input_i": "-20.1", "input_tp": "-3.0", "input_lra": "6.0", "input_thresh": "-30.5", "target_offset": "0.2"}
    args = _audio_args(v, "clean", m)
    af = args[args.index("-af") + 1]
    assert af.startswith("highpass=f=70,afftdn=") and "loudnorm=I=-14" in af and "measured_I=-20.1" in af
    assert "linear=true" in af and af.endswith("aresample=48000") and args[-3:] == ["aac", "-b:a", "192k"]
    v.audio = None
    assert _audio_args(v, "clean", m) == []


def test_blurred_fill_keeps_the_whole_picture_and_is_the_apps_size():
    from o3in.reframe import _fill_graph, fill_size
    assert fill_size(_video(1920, 1080), "9:16") == (1080, 1920)
    barred = _video(1280, 720, (0.125, 0.0, 0.875, 1.0))  # a 960x720 picture inside bars
    assert fill_size(barred, "9:16") == (1080, 1920) and fill_size(barred, "16:9") == (1920, 1080)
    g = _fill_graph(barred, "9:16")
    assert g.startswith("[0:v:0]crop=960:720:160:0,split") and "boxblur" in g and g.endswith("setsar=1[v]")


def test_captions_are_short_phrases_that_light_up_word_by_word():
    from o3in.captions import Word, ass, group, srt
    said = "So this is how it works, you see. Then we wait and after a long pause it starts again"
    words, t = [], 0.0
    for w in said.split():
        if w == "after":
            t += 1.0  # a pause
        words.append(Word(w, t, t + 0.25))
        t += 0.3
    caps = group(words)
    texts = [c.text for c in caps]
    assert texts[:3] == ["So this is how", "it works,", "you see."]                  # four words at most, comma, full stop
    assert "Then we wait and" in texts and any(x.startswith("after") for x in texts)  # a pause starts a new one
    assert all(len(c.words) <= 4 and a.end <= b.start for c, a, b in zip(caps, caps, caps[1:]))
    assert srt(caps).startswith("1\n00:00:00,000 --> 00:00:01,200\nSo this is how\n\n2\n")
    doc = ass(caps, 1080, 1920)
    events = [l for l in doc.splitlines() if l.startswith("Dialogue:")]
    assert len(events) == len(words) and "PlayResX: 1080" in doc
    assert "{\\c&H00E5FF&}this{\\c&HFFFFFF&}" in events[1]  # the spoken word is lit
    assert ass([group([Word("{bad}\\", 0, 1)])[0]], 100, 100).count("{bad}") == 0  # no styling from speech


def test_the_android_engine_works_without_the_desktop_only_framing_files(tmp_path):
    """The Android app leaves out reframe.py and captions.py (see android/app/build.gradle.kts)."""
    import subprocess, sys
    pkg = tmp_path / "o3in"
    shutil.copytree(Path(__file__).resolve().parent.parent / "o3in", pkg,
                    ignore=shutil.ignore_patterns("web", "app.py", "update.py", "cli.py", "reframe.py", "captions.py",
                                                  "__pycache__"))
    code = ("import o3in.android, o3in.queue, sys; "
            "assert 'o3in.reframe' not in sys.modules and 'o3in.captions' not in sys.modules; print('ok')")
    out = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, capture_output=True, text=True)
    assert out.stdout.strip() == "ok", out.stderr[-800:]


def test_captions_are_sized_to_each_shape_and_never_need_more_than_two_lines():
    from o3in.captions import LETTER, MAX_CHARS, caption_layout
    sizes = {}
    for shape, (w, h) in {"9:16": (1080, 1920), "4:5": (1080, 1350), "1:1": (1080, 1080), "16:9": (1920, 1080)}.items():
        size, below, side = caption_layout(w, h)
        assert 2 * (w - 2 * side) >= LETTER * size * MAX_CHARS   # a whole caption fits on 2 lines
        assert 0.03 * h < size < 0.08 * h                          # readable, not shouting
        sizes[shape] = (size, below / h)
    assert sizes["9:16"][1] > sizes["4:5"][1] > sizes["16:9"][1]   # above the apps' buttons only on tall videos
    small, big = caption_layout(404, 720)[0], caption_layout(1080, 1920)[0]
    assert abs(small / 404 - big / 1080) < 0.005                   # the same look at any resolution


def test_audio_from_a_combined_file_is_saved_as_a_file_type_players_open():
    from o3in import merge
    assert merge.AUDIO_HOME["aac"] == "m4a" and merge.AUDIO_HOME["opus"] == "opus"
    from o3in.quality import SILENT, MediaFormat, select
    silent = [MediaFormat(id="v", ext="mp4", width=720, height=1280, vcodec="avc1", acodec="none")]
    assert SILENT in select(silent).notes


def test_framing_quality_sets_the_size():
    from o3in import reframe as R
    assert R.options({})["quality"] == "high" and R.options({"quality": "best"})["quality"] == "best"
    assert R.options({"quality": "huge"})["quality"] == "high"
    v = R.Video(Path("x.mp4"), 3840, 2160, 30.0, 10.0, True)
    assert R.output_size(v, "9:16", R.QUALITIES["high"][1]) == (1080, 1920)
    assert R.output_size(v, "9:16", R.QUALITIES["small"][1]) == (720, 1280)
    assert R.output_size(v, "9:16", R.QUALITIES["best"][1]) == (1214, 2160)   # the whole 4K crop, not made bigger
    # A 9:16 slice is a third of a wide video: 1080 across needs a 4K download, 720 needs 1440p.
    assert R.SOURCE["high"]["max_height"] == 2160 and R.SOURCE["small"]["max_height"] == 1440
    assert R.SOURCE["best"]["mode"] == "original"


def test_captions_are_drawn_as_timed_pictures_when_ffmpeg_has_no_libass(tmp_path):
    pytest.importorskip("PIL")
    from PIL import Image
    from o3in.captions import Caption, Word, pictures
    caps = [Caption([Word("Hello", 0.5, 0.9), Word("there", 1.0, 1.5)], 0.5, 1.5),
            Caption([Word("again", 2.0, 2.6)], 2.0, 2.6)]
    name = pictures(caps, 404, 720, tmp_path)
    lines = (tmp_path / name).read_text().splitlines()
    files = [l.split("'")[1] for l in lines if l.startswith("file")]
    times = [float(l.split()[1]) for l in lines if l.startswith("duration")]
    assert files[:4] == ["none.png", "cap00001.png", "cap00002.png", "none.png"]  # silent start, one per word, gap
    assert abs(sum(times[:-1]) - 2.6) < 0.01                                       # in time with the speech
    lit = Image.open(tmp_path / "cap00001.png")
    assert lit.size == (404, 720) and lit.mode == "RGBA"
    assert lit.getpixel((0, 0))[3] == 0                                            # see-through around the words
    assert (255, 229, 0, 255) in {c for _, c in lit.getcolors(1 << 20)}                     # the spoken word is yellow


def test_ffmpeg_gets_trusted_certificates_for_https_links():
    from o3in import runtime
    env = {}
    runtime.use_certificates(env)
    pytest.importorskip("certifi")
    assert env["SSL_CERT_FILE"].endswith(".pem")
    mine = {"SSL_CERT_FILE": "/my/own.pem"}
    runtime.use_certificates(mine)
    assert mine["SSL_CERT_FILE"] == "/my/own.pem"                                  # the person's own setting stays


def test_a_join_is_not_refused_because_webm_writes_the_frame_rate_differently():
    from o3in.merge import StreamProps, same_streams
    mp4 = StreamProps("vp9", 1280, 720, "24000/1001", "yuv420p", "bt709", "bt709")
    webm = StreamProps("vp9", 1280, 720, "26929/1123", "yuv420p", "bt709", "bt709")  # the same 23.976 fps
    assert same_streams([mp4], [webm])
    assert not same_streams([mp4], [StreamProps("vp9", 1280, 720, "50/1", "yuv420p", "bt709", "bt709")])
    assert not same_streams([mp4], [StreamProps("vp9", 640, 360, "24000/1001", "yuv420p", "bt709", "bt709")])


def test_frame_page_downloads_keep_only_the_framed_versions(tmp_path, monkeypatch):
    from o3in import queue as q
    from o3in.engine import DownloadResult
    dest = tmp_path / "Downloads"
    dest.mkdir()
    (dest / "clip (9x16).mp4").write_bytes(b"older one")       # a name already taken

    from o3in import reframe

    def fake_reframe(path, shapes, progress=None, stage=None, **opts):
        out = Path(path).with_name("clip (9x16).mp4")
        out.write_bytes(b"framed")
        return [out], []
    monkeypatch.setattr(reframe, "reframe", fake_reframe)
    monkeypatch.setattr(reframe, "missing", lambda: None)

    class Eng:
        config = type("C", (), {"download_dir": str(dest), "retries": 0, "concurrency": 1})()
        def analyse(self, url):
            return type("P", (), {"title": "Clip", "id": "1", "platform": "x", "thumbnails": []})()
        def download(self, post, prefs, progress, root=None):
            assert Path(root) != dest                             # not into the person's folder
            (Path(root) / "x").mkdir()
            f = Path(root) / "x" / "clip.mp4"; f.write_bytes(b"original")
            return DownloadResult(post, files=[f], notes=[])
    dq = q.DownloadQueue(Eng(), concurrency=1)
    job = dq.add("https://x.com/a/status/1", frames=["9:16"], only_framed=True)
    dq.wait()
    assert job.status == "done", job.error
    assert job.files == [str(dest / "x" / "clip (9x16).mp4")]   # only the framed one, in its usual subfolder
    assert not (dest / "x" / "clip.mp4").exists() and not Path(job.files[0]).with_name("clip.mp4").exists()
    assert (dest / "clip (9x16).mp4").read_bytes() == b"older one"


def test_a_download_that_is_framed_is_one_bar_that_never_starts_again():
    from o3in.queue import DOWNLOAD_SHARE, Job
    j = Job(1, "u", Preferences(), frames=["9:16"])
    j.status = "downloading"
    j.step(0.0, DOWNLOAD_SHARE)
    j.progress({"status": "downloading", "downloaded_bytes": 50, "total_bytes": 100})
    half = j.to_dict()["percent"]
    assert abs(half - DOWNLOAD_SHARE / 2) < 0.1
    j.progress({"status": "downloading", "downloaded_bytes": 100, "total_bytes": 100})
    j.status = "framing"
    j.step(DOWNLOAD_SHARE, 100.0)
    assert j.to_dict()["percent"] >= DOWNLOAD_SHARE - 0.1        # carries on, not back to 0
    j.shown = 50
    assert abs(j.to_dict()["percent"] - (DOWNLOAD_SHARE + (100 - DOWNLOAD_SHARE) / 2)) < 0.1
    j.status = "done"
    assert j.to_dict()["percent"] == 100.0


def test_a_video_sent_from_the_page_is_framed_in_a_private_folder_and_only_the_copies_are_kept(tmp_path, monkeypatch):
    import http.client, json as _json, threading
    from urllib.parse import quote
    from o3in import queue as q, reframe
    from o3in.web import _Server, make_handler
    dest = tmp_path / "Downloads"
    dest.mkdir()
    seen = {}

    def fake_reframe(path, shapes, progress=None, stage=None, **opts):
        seen.update(path=Path(path), data=Path(path).read_bytes(), opts=opts)
        out = Path(path).with_name("My trip (9x16).mp4")
        out.write_bytes(b"framed")
        return [out], []
    monkeypatch.setattr(reframe, "reframe", fake_reframe)
    monkeypatch.setattr(reframe, "missing", lambda: None)
    eng = type("E", (), {"config": type("C", (), {"download_dir": str(dest), "retries": 0, "concurrency": 1})()})()
    dq = q.DownloadQueue(eng, concurrency=1)
    srv = _Server(("127.0.0.1", 0), make_handler(eng, dq, set(), token="t"))
    port = srv.server_address[1]
    host = f"127.0.0.1:{port}"
    srv.RequestHandlerClass = make_handler(eng, dq, {host}, token="t")
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def send(name, data, opts):
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        c.request("POST", "/api/frame-upload", body=data, headers={
            "Host": host, "X-O3in-Token": "t", "Content-Type": "application/octet-stream",
            "X-O3in-Name": quote(name), "X-O3in-Options": quote(_json.dumps(opts))})
        r = c.getresponse(); body = _json.loads(r.read() or b"{}"); c.close()
        return r.status, body
    try:
        opts = {"frames": ["9:16"], "frame_options": {"captions": True, "quality": "best"}}
        assert send("../../My trip.mp4", b"my video", opts)[0] == 200   # a name, never a path
        dq.wait()
        job = dq.jobs()[0]
        assert job.status == "done", job.error
        assert seen["data"] == b"my video" and seen["path"].name == "My trip.mp4"
        assert seen["opts"]["captions"] and seen["opts"]["quality"] == "best"
        assert job.files == [str(dest / "My trip (9x16).mp4")]
        assert sorted(p.name for p in dest.iterdir()) == ["My trip (9x16).mp4"]  # not the sent copy
        assert not seen["path"].parent.exists()                                    # the private folder is gone
        assert send("notes.txt", b"x", opts)[0] == 400
        assert send("clip.mp4", b"x", {"frames": []})[0] == 400
    finally:
        srv.shutdown(); srv.server_close()


def test_indian_scripts_are_written_in_english_letters_the_way_people_type():
    from o3in.romanize import romanize, script_of
    assert romanize("क्या हाल है") == "kya haal hai"                 # Hinglish
    assert romanize("मैं ठीक हूँ, समझना करना") == "main theek hun, samajhna karna"
    assert romanize("बहुत अच्छा प्यार") == "bahut accha pyaar"
    assert romanize("చాలా బాగుంది") == "chala bagundi"              # Tinglish
    assert romanize("నేను నీకు అమ్మ") == "nenu neeku amma"
    assert romanize("ಕನ್ನಡ") == "kannada" and romanize("എന്താ വിശേഷം") == "enta vishesham"
    assert romanize("Hello भाई १२३!") == "Hello bhaai 123!"         # English and digits kept
    assert romanize("Привет") == "Privet" and romanize("你好") == "你好"
    assert script_of("ok నేను") == "telugu" and script_of("hello") == "latin" and script_of("مرحبا") == "arabic"


def test_caption_options_and_which_speech_model_hears_them():
    from o3in import captions, reframe
    o = reframe.options({"captions": True, "caption_language": "HI", "caption_letters": "roman"})
    assert o["caption_language"] == "hi" and o["caption_letters"] == "roman"
    o = reframe.options({"caption_language": "../x", "caption_letters": "klingon"})
    assert o["caption_language"] == "" and o["caption_letters"] == "native"
    assert captions.model_for("en") == "small"
    assert captions.model_for("hi") == "turbo" and captions.model_for("te", "roman") == "turbo"
    assert captions.model_for("te", "english") == "small"            # turbo can't translate well
    assert set(captions.LETTERS) == {"native", "roman", "english"} and captions.LANGUAGES[""]


def test_other_scripts_are_split_into_timed_words_and_drawn_with_a_font_that_has_their_letters(monkeypatch):
    from o3in import captions as c
    seg = type("S", (), {})
    a, b, junk = seg(), seg(), seg()
    a.text, a.t0, a.t1 = " क्या हाल है? ", 100, 300
    b.text, b.t0, b.t1 = "[संगीत]", 300, 400
    junk.text, junk.t0, junk.t1 = "�", 400, 410
    words = c._words_by_sentence([a, b, junk])
    assert [w.text for w in words] == ["क्या", "हाल", "है?"]
    assert words[0].start == 1.0 and abs(words[-1].end - 3.0) < 1e-9
    assert all(x.end <= y.start + 1e-9 for x, y in zip(words, words[1:]))
    caps = c.group(words)
    monkeypatch.setattr(c.sys, "platform", "darwin")
    monkeypatch.setattr(c.os, "name", "posix")
    assert c.font_name(caps) == "Kohinoor Devanagari" and "Kohinoor Devanagari" in c.ass(caps, 1080, 1920)
    # No libass and no raqm: Pillow can't join Hindi letters, so they are written in English letters.
    monkeypatch.setattr(c, "how_drawn", lambda: "pictures")
    monkeypatch.setattr(c, "_shapes_text", lambda: False)
    out, note = c.drawable(caps)
    assert [w.text for w in out[0].words] == ["kya", "haal", "hai?"] and "English letters" in note
    monkeypatch.setattr(c, "how_drawn", lambda: "libass")
    hi = c.group(c._words_by_sentence([a]))
    assert c.drawable(hi) == (hi, None)
