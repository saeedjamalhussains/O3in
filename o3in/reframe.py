"""Auto framing: vertical, portrait, square or wide versions of a video that keep the subject in
the picture (Reels, Shorts, TikTok and the rest).

How it works:
1. Look at the video five times a second, small and in grey (ffmpeg decodes, numpy measures).
2. In each look, find what matters: faces first (OpenCV's built-in face finder), otherwise where
   things move and where the detail is, nudged towards the middle.
3. Split the video at its cuts. Within a shot, the camera holds still while the subject stays
   near the middle and glides after it, easing in and out, when it leaves; wide shots of people
   get a gentle zoom.
4. Crop along that path and encode once (H.264, MP4). The sound is copied unchanged when MP4 can
   hold it, or evened out to the loudness social apps use, optionally with less background noise.
Instead of cropping, a version can also show the whole picture over a blurred copy of itself.

Cropping changes the picture, so the new versions are re-encoded; the original file is kept as
it is. Nothing leaves the computer.
"""

from __future__ import annotations

import json
import math
import os
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from . import runtime
from .merge import ffmpeg_path, ffprobe_path

# id: (width, height, what it is for). The order is the order they are offered in.
ASPECTS: dict[str, tuple[int, int, str]] = {
    "9:16": (9, 16, "Reels, Shorts, TikTok"),
    "4:5": (4, 5, "Instagram and Facebook posts"),
    "1:1": (1, 1, "Square"),
    "16:9": (16, 9, "Wide, for YouTube"),
}
SAMPLE_FPS = 5        # looks per second
SAMPLE_WIDTH = 320    # pixels across, for the looks
SHORT_SIDE = 1080     # the new versions are at most 1080 on their short side (what the apps show)
VIDEO_EXTS = {".mp4", ".mkv", ".webm", ".mov", ".m4v"}
_COPY_AUDIO = {"aac", "mp3", "alac", "ac3", "eac3"}  # MP4 holds these as they are


class ReframeError(Exception):
    pass


def missing() -> str | None:
    """Why auto framing can't run here, or None when it can."""
    if not ffmpeg_path() or not ffprobe_path():
        return "Auto framing needs ffmpeg."
    try:
        import numpy  # noqa: F401
    except ImportError:
        return "Auto framing needs numpy (pip install numpy opencv-python-headless)."
    return None


def _faces_available() -> bool:
    try:
        import cv2  # noqa: F401
        return True
    except ImportError:
        return False


# ----------------------------------------------------------------- the video

@dataclass
class Video:
    path: Path
    width: int    # as shown (after any rotation)
    height: int
    duration: float
    fps: float
    audio: str | None  # codec of the first sound track
    # The part with picture, without black bars (left, top, right, bottom, 0–1). Found by look().
    content: tuple[float, float, float, float] = (0.0, 0.0, 1.0, 1.0)

    def box(self) -> tuple[int, int, int, int]:
        """The picture without bars, in pixels: left, top, width, height."""
        l, t, r, b = self.content
        x, y = int(l * self.width) // 2 * 2, int(t * self.height) // 2 * 2
        return x, y, int((r - l) * self.width) // 2 * 2, int((b - t) * self.height) // 2 * 2


def probe(path: Path) -> Video:
    proc = subprocess.run(
        [ffprobe_path(), "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(path)],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120, **runtime.no_window())
    try:
        info = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError:
        info = {}
    streams = info.get("streams") or []
    v = next((s for s in streams if s.get("codec_type") == "video" and not (s.get("disposition") or {}).get("attached_pic")), None)
    if not v or not v.get("width"):
        raise ReframeError("This file has no video to frame.")
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    w, h = int(v["width"]), int(v["height"])
    rotation = 0
    for sd in v.get("side_data_list") or []:
        if "rotation" in sd:
            rotation = int(float(sd["rotation"]))
    rotation = int((v.get("tags") or {}).get("rotate", rotation) or 0)
    if abs(rotation) % 180 == 90:
        w, h = h, w
    try:
        num, den = (v.get("avg_frame_rate") or v.get("r_frame_rate") or "30/1").split("/")
        fps = float(num) / float(den) if float(den) else 30.0
    except (ValueError, ZeroDivisionError):
        fps = 30.0
    duration = float(v.get("duration") or (info.get("format") or {}).get("duration") or 0)
    return Video(Path(path), w, h, duration, fps if 0 < fps < 241 else 30.0, (a or {}).get("codec_name"))


def crop_size(video: Video, aspect: str) -> tuple[int, int]:
    """The largest window of this shape that fits the picture (without black bars), in even pixels."""
    aw, ah, _ = ASPECTS[aspect]
    _, _, pw, ph = video.box()
    if pw * ah > ph * aw:  # the picture is wider than the shape: crop the sides
        h = ph
        w = h * aw / ah
    else:
        w = pw
        h = w * ah / aw
    return int(w) // 2 * 2, int(h) // 2 * 2


def output_size(video: Video, aspect: str, short: int = SHORT_SIDE) -> tuple[int, int]:
    """The crop, made smaller to `short` on its short side if it is bigger. Never made bigger."""
    cw, ch = crop_size(video, aspect)
    scale = min(1.0, short / min(cw, ch))
    return int(cw * scale) // 2 * 2, int(ch * scale) // 2 * 2


def fits_already(video: Video, aspect: str) -> bool:
    """The video already has this shape (within 2%) and no black bars: nothing to frame."""
    aw, ah, _ = ASPECTS[aspect]
    return video.content == (0.0, 0.0, 1.0, 1.0) and abs(video.width / video.height - aw / ah) < 0.02 * aw / ah


# ----------------------------------------------------------------- looking

@dataclass
class Look:
    t: float
    faces: list[tuple[float, float, float, float]] = field(default_factory=list)  # x, y, w, h (0–1)
    cx: float = 0.5   # where the interest is when there are no faces (0–1)
    cy: float = 0.5
    cut: bool = False  # a new shot starts here


def _frames(video: Video):
    """Grey frames, SAMPLE_FPS a second, SAMPLE_WIDTH across."""
    import numpy as np
    w = SAMPLE_WIDTH
    h = max(2, int(round(w * video.height / video.width / 2)) * 2)
    proc = subprocess.Popen(
        [ffmpeg_path(), "-v", "error", "-nostdin", "-i", str(video.path), "-map", "0:v:0", "-an", "-sn",
         "-vf", f"fps={SAMPLE_FPS},scale={w}:{h}:flags=area", "-pix_fmt", "gray", "-f", "rawvideo", "-"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **runtime.no_window())
    size = w * h
    try:
        while True:
            buf = proc.stdout.read(size)
            if len(buf) < size:
                break
            yield np.frombuffer(buf, dtype=np.uint8).reshape(h, w)
    finally:
        proc.stdout.close()
        proc.kill()
        proc.wait()


def _face_finder():
    try:
        import cv2
    except ImportError:
        return None
    base = Path(cv2.data.haarcascades)
    front = cv2.CascadeClassifier(str(base / "haarcascade_frontalface_default.xml"))
    side = cv2.CascadeClassifier(str(base / "haarcascade_profileface.xml"))
    if front.empty():
        return None

    def find(gray):
        h, w = gray.shape
        small = max(14, int(w * 0.035))
        eq = cv2.equalizeHist(gray)
        boxes = list(front.detectMultiScale(eq, scaleFactor=1.1, minNeighbors=5, minSize=(small, small)))
        if not boxes and not side.empty():
            boxes = list(side.detectMultiScale(eq, scaleFactor=1.1, minNeighbors=5, minSize=(small, small)))
            flipped = side.detectMultiScale(eq[:, ::-1].copy(), scaleFactor=1.1, minNeighbors=5, minSize=(small, small))
            boxes += [(w - x - bw, y, bw, bh) for x, y, bw, bh in flipped]
        return [(x / w, y / h, bw / w, bh / h) for x, y, bw, bh in boxes]
    return find


def _interest(gray, prev, np) -> tuple[float, float]:
    """Where to look when there are no faces: movement and detail, nudged to the middle."""
    g = gray.astype(np.float32)
    h, w = g.shape
    detail = np.zeros_like(g)
    detail[:, 1:] += np.abs(np.diff(g, axis=1))
    detail[1:, :] += np.abs(np.diff(g, axis=0))
    score = detail / (detail.mean() + 1e-3) * 0.4
    if prev is not None:
        motion = np.abs(g - prev.astype(np.float32))
        if motion.mean() > 1.0:  # real movement, not noise
            score += motion / (motion.mean() + 1e-3)
    ys, xs = np.mgrid[0:h, 0:w]
    middle = np.exp(-(((xs / w - 0.5) / 0.35) ** 2 + ((ys / h - 0.5) / 0.4) ** 2) / 2)
    score *= middle
    top = score >= np.quantile(score, 0.95)
    weights = score[top]
    if weights.sum() <= 0:
        return 0.5, 0.5
    return float((xs[top] * weights).sum() / weights.sum() / w), float((ys[top] * weights).sum() / weights.sum() / h)


def look(video: Video, progress=None) -> list[Look]:
    """Look through the whole video once. The same looks serve every shape."""
    import numpy as np
    find_faces = _face_finder()
    looks: list[Look] = []
    prev = prev_small = None
    brightest_col = brightest_row = None
    expected = max(1, int(video.duration * SAMPLE_FPS))
    for i, gray in enumerate(_frames(video)):
        small = gray[::8, ::8].astype(np.int16)
        cut = prev_small is not None and float(np.abs(small - prev_small).mean()) > 30
        cx, cy = _interest(gray, None if cut else prev, np)
        looks.append(Look(i / SAMPLE_FPS, find_faces(gray) if find_faces else [], cx, cy, cut or i == 0))
        prev, prev_small = gray, small
        col, row = gray.max(axis=0), gray.max(axis=1)
        brightest_col = col if brightest_col is None else np.maximum(brightest_col, col)
        brightest_row = row if brightest_row is None else np.maximum(brightest_row, row)
        if progress and i % 10 == 0:
            progress(min(1.0, i / expected))
    if not looks:
        raise ReframeError("ffmpeg couldn't read the video's pictures.")
    _keep_steady_faces(looks)
    video.content = _without_bars(brightest_col, brightest_row, np)
    _into_picture(looks, video.content)
    return looks


def _without_bars(col, row, np) -> tuple[float, float, float, float]:
    """Black bars are edges that stay dark for the whole video."""
    def span(line):
        lit = np.nonzero(line > 24)[0]
        if not len(lit):
            return 0.0, 1.0
        a, b = lit[0] / len(line), (lit[-1] + 1) / len(line)
        if b - a < 0.5 or (a < 0.01 and b > 0.99):  # mostly dark, or no bars: use it all
            return 0.0, 1.0
        return round(float(a), 3), round(float(b), 3)
    left, right = span(col)
    top, bottom = span(row)
    return left, top, right, bottom


def _into_picture(looks: list[Look], content) -> None:
    """Express every position within the picture (bars removed), 0–1."""
    l, t, r, b = content
    if (l, t, r, b) == (0.0, 0.0, 1.0, 1.0):
        return
    w, h = r - l, b - t
    for lk in looks:
        lk.cx, lk.cy = (lk.cx - l) / w, (lk.cy - t) / h
        lk.faces = [((x - l) / w, (y - t) / h, fw / w, fh / h) for x, y, fw, fh in lk.faces]


def _keep_steady_faces(looks: list[Look]) -> None:
    """A face found in one look only is usually a mistake (a pattern, a shadow). Keep faces that
    are also near the same place in the look before or after, within the same shot."""
    def near(f, others):
        fx, fy = f[0] + f[2] / 2, f[1] + f[3] / 2
        return any(abs(fx - (o[0] + o[2] / 2)) < 0.08 and abs(fy - (o[1] + o[3] / 2)) < 0.12 for o in others)
    kept = []
    for i, lk in enumerate(looks):
        before = looks[i - 1].faces if i > 0 and not lk.cut else []
        after = looks[i + 1].faces if i + 1 < len(looks) and not looks[i + 1].cut else []
        kept.append([f for f in lk.faces if near(f, before) or near(f, after)])
    for lk, faces in zip(looks, kept):
        lk.faces = faces


# ----------------------------------------------------------------- the camera
#
# Like a calm camera operator on a tripod: hold still while the subject stays near the middle (a
# "dead zone"), and only when it has clearly moved away, make one slow, eased move to it, then
# rest again before the next. What the camera follows is steadied first, so a flicker in where
# the faces or the action seem to be never moves it. The whole video is known in advance, so
# the glide is smoothed both ways in time: the camera starts moving a moment before the subject
# does, instead of lagging behind it. The zoom is chosen once per shot (no "breathing" inside a
# shot), and in wide shots of people it is a gentle one, never so far that the picture turns soft.
# The window moves in whole pixels (not pairs of them), so slow pans don't judder.

CAMERA_RATE = 30      # camera positions per second (at most; fewer for slower videos)
FACE_SHARE = 0.2      # zoom until the main face is about this much of the picture's height
MAX_ZOOM = 1.5
SHARPNESS = 0.8       # never zoom so far that the window is smaller than 80% of the output


@dataclass
class Shot:
    t: float      # seconds
    x: int        # the window's top-left corner and size, in the video's pixels
    y: int
    w: int
    h: int


def _faces_target(lk: Look, fw: float, fh: float, zmax: float):
    """(x, y, zoom) for the faces in this look, or None. x, y: the window's middle (0–1)."""
    if not lk.faces:
        return None
    biggest = max(lk.faces, key=lambda f: f[2] * f[3])
    group = [f for f in lk.faces if f[2] * f[3] >= 0.4 * biggest[2] * biggest[3]]
    left, right = min(f[0] for f in group), max(f[0] + f[2] for f in group)
    if right - left > fw * 0.9:  # everyone won't fit: follow the main face
        group, left, right = [biggest], biggest[0], biggest[0] + biggest[2]
    top, bottom = min(f[1] for f in group), max(f[1] + f[3] for f in group)
    face_h = max(f[3] for f in group)
    zoom = FACE_SHARE * fh / max(face_h, 1e-3)              # the face fills about FACE_SHARE…
    zoom = min(zoom, fw / max((right - left) * 1.6, 1e-3))   # …with room around the whole group
    zoom = min(max(zoom, 1.0), zmax)
    # Faces sit a little above the middle, with room for the shoulders below.
    return (left + right) / 2, (top + bottom) / 2 + 0.12 * fh / zoom, zoom


def _steady(values: list[float], span: int) -> list[float]:
    """A running median over `span` looks: keeps real movement, drops one-off flickers."""
    if span < 2 or len(values) < 3:
        return list(values)
    half, out = span // 2, []
    for i in range(len(values)):
        win = sorted(values[max(0, i - half):i + half + 1])
        out.append(win[len(win) // 2])
    return out


def _hold(targets: list[float], dead: float, confirm: int, rest: int = 0) -> list[float]:
    """Stay put while the target is within `dead` of where the camera is; when it has been
    outside for `confirm` looks in a row, move to where it is heading. After a move, stay put for
    at least `rest` looks, so the camera never keeps re-framing."""
    ordered = sorted(targets[:SAMPLE_FPS])
    goal = ordered[len(ordered) // 2]
    out, outside, since = [], 0, rest
    for i, t in enumerate(targets):
        outside = outside + 1 if abs(t - goal) > dead else 0
        since += 1
        if outside >= confirm and since >= rest:
            ahead = sorted(targets[i:i + SAMPLE_FPS])
            goal, outside, since = ahead[len(ahead) // 2], 0, 0
        out.append(goal)
    return out


def _glide(values: list[float], omega: float, dt: float) -> list[float]:
    """A critically damped spring run forwards then backwards: starts gently, stops gently,
    never overshoots, and isn't late."""
    def run(seq):
        x, v, out = seq[0], 0.0, []
        for g in seq:
            v += (omega * omega * (g - x) - 2 * omega * v) * dt
            x += v * dt
            out.append(x)
        return out
    if len(values) < 3:
        return list(values)
    return run(run(values)[::-1])[::-1]


def _fill_gaps(values: list):
    """Where a face was missed for a moment, use the faces either side of it."""
    known = [i for i, v in enumerate(values) if v is not None]
    out = []
    for i, v in enumerate(values):
        if v is not None:
            out.append(v)
            continue
        before = next((k for k in reversed(known) if k < i), None)
        after = next((k for k in known if k > i), None)
        if before is not None and after is not None:
            a = (i - before) / (after - before)
            out.append(tuple(p + a * (q - p) for p, q in zip(values[before], values[after])))
        else:
            out.append(values[before if before is not None else after])
    return out


def max_zoom(video: Video, aspect: str, short: int = SHORT_SIDE) -> float:
    cw, ch = crop_size(video, aspect)
    ow, oh = output_size(video, aspect, short)
    return max(1.0, min(MAX_ZOOM, min(cw, ch) / (min(ow, oh) * SHARPNESS)))


def camera(looks: list[Look], video: Video, aspect: str, short: int = SHORT_SIDE) -> list[Shot]:
    """Where the window is, CAMERA_RATE times a second."""
    cw, ch = crop_size(video, aspect)
    px, py, pw, ph = video.box()
    fw, fh = cw / pw, ch / ph  # the full window's size within the picture, 0–1
    zmax = max_zoom(video, aspect, short)
    rate = min(CAMERA_RATE, max(1, round(video.fps)))
    shots: list[list[Look]] = []
    for lk in looks:
        if lk.cut or not shots:
            shots.append([])
        shots[-1].append(lk)

    path: list[Shot] = []
    for n, shot in enumerate(shots):
        faces = [_faces_target(lk, fw, fh, zmax) for lk in shot]
        if any(faces):
            targets = _fill_gaps(faces)  # faces lead the shot
        else:
            targets = [(lk.cx, lk.cy, 1.0) for lk in shot]
        # One zoom for the whole shot: the zoom most of it wants.
        lz = sorted(math.log(t[2]) for t in targets)
        zs = [lz[len(lz) // 2]] * len(targets)
        span = SAMPLE_FPS if any(faces) else 2 * SAMPLE_FPS  # the action flickers more than faces
        rest = int(1.5 * SAMPLE_FPS)
        xs = _hold(_steady([t[0] for t in targets], span), dead=(0.14 if any(faces) else 0.2) * fw,
                   confirm=SAMPLE_FPS // 2 + 1, rest=rest)
        ys = _hold(_steady([t[1] for t in targets], span), dead=(0.1 if any(faces) else 0.16) * fh,
                   confirm=SAMPLE_FPS // 2 + 1, rest=rest)
        # From looks (5 a second) to camera positions (up to 30 a second), then glide.
        t0 = shot[0].t
        t1 = shots[n + 1][0].t if n + 1 < len(shots) else shot[-1].t + 1 / SAMPLE_FPS
        times = [t0 + k / rate for k in range(max(1, round((t1 - t0) * rate)))]
        at = lambda seq, t: seq[min(len(seq) - 1, int((t - t0) * SAMPLE_FPS))]  # noqa: E731
        dt = 1 / rate
        # Slow springs: a move across the window takes about a second and a half.
        gx = _glide([at(xs, t) for t in times], 2.4, dt)
        gy = _glide([at(ys, t) for t in times], 2.0, dt)
        gz = _glide([at(zs, t) for t in times], 2.0, dt)
        for t, x, y, lz in zip(times, gx, gy, gz):
            z = min(max(math.exp(lz), 1.0), zmax)
            h = max(2, int(round(ch / z / 2)) * 2)
            w = min(cw, max(2, int(round(h * cw / ch / 2)) * 2))
            ww, wh = w / pw, h / ph
            left = px + min(max(x - ww / 2, 0.0), 1 - ww) * pw
            top = py + min(max(y - wh / 2, 0.0), 1 - wh) * ph
            path.append(Shot(round(t, 4), int(round(left)), int(round(top)), w, h))
    return path


# ----------------------------------------------------------------- making the file

def _encoder(crf: int = 18) -> list[str]:
    """H.264 at this quality (x264's CRF scale: lower is better), with the best encoder here."""
    try:
        out = subprocess.run([ffmpeg_path(), "-hide_banner", "-encoders"], capture_output=True, text=True,
                             encoding="utf-8", errors="replace", timeout=30, **runtime.no_window()).stdout
    except (OSError, subprocess.SubprocessError):
        out = ""
    if " libx264 " in out:
        return ["-c:v", "libx264", "-preset", "slow" if crf <= 16 else "medium", "-crf", str(crf), "-pix_fmt", "yuv420p"]
    if " h264_videotoolbox " in out:
        return ["-c:v", "h264_videotoolbox", "-q:v", str(int(max(40, min(85, 115 - 2.5 * crf)))), "-pix_fmt", "yuv420p"]
    if " h264_mf " in out:
        return ["-c:v", "h264_mf", "-quality", str(max(60, 136 - 2 * crf)), "-pix_fmt", "yuv420p"]
    return ["-c:v", "mpeg4", "-q:v", str(max(1, crf // 8)), "-pix_fmt", "yuv420p"]


def _commands(path: list[Shot]) -> str:
    """ffmpeg sendcmd lines that move and size the crop window; only what changes is sent."""
    lines, last = [], None
    for s in path:
        parts = []
        if last is None or (s.w, s.h) != (last.w, last.h):
            parts += [f"crop w {s.w}", f"crop h {s.h}"]
        if last is None or s.x != last.x:
            parts.append(f"crop x {s.x}")
        if last is None or s.y != last.y:
            parts.append(f"crop y {s.y}")
        if parts:
            lines.append(f"{s.t:.3f} " + ", ".join(parts) + ";")
        last = s
    return "\n".join(lines) + "\n"


# ----------------------------------------------------------------- sound
#
# "even": the loudness social apps play at (-14 LUFS, peaks under -1.5 dB), measured first and
# then applied as one steady change, so nothing pumps. "clean": also takes out rumble and steady
# background noise (fans, hum, hiss), gently. Filters keep every sample's time, so the sound
# stays in step with the picture.

SOUNDS = {"keep": "As it is", "even": "Even loudness", "clean": "Even loudness + less noise"}
FITS = {"follow": "Follow the subject", "blur": "Whole picture, blurred sides"}
# Quality of the new copies: (label, short side at most, H.264 CRF). The apps show 1080 at most,
# so "high" is what they keep; "best" keeps 4K sources sharp for editing; "small" is quick to send.
QUALITIES = {"high": ("High · 1080p", 1080, 18), "best": ("Best · up to 4K", 2160, 16),
             "small": ("Smaller file · 720p", 720, 22)}
# How good a copy of a linked video to download first, for each quality.
SOURCE = {"high": {"mode": "balanced"}, "best": {"mode": "original"}, "small": {"mode": "balanced", "max_height": 720}}
_LOUD = "I=-14:TP=-1.5:LRA=11"
_CLEAN = "highpass=f=70,afftdn=nr=10:nf=-45:tn=1"


def measure_loudness(video: Video, sound: str) -> dict | None:
    """The first pass of the loudness change; None when there is nothing to measure."""
    if not video.audio or sound not in ("even", "clean"):
        return None
    af = (_CLEAN + "," if sound == "clean" else "") + f"loudnorm={_LOUD}:print_format=json"
    proc = subprocess.run([ffmpeg_path(), "-hide_banner", "-nostdin", "-i", str(video.path), "-map", "0:a:0", "-vn",
                           "-af", af, "-f", "null", "-"], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=3600, **runtime.no_window())
    text = proc.stderr
    try:
        found = json.loads(text[text.rindex("{"):text.rindex("}") + 1])
        if not math.isfinite(float(found["input_i"])):  # silence
            return None
        return found
    except (ValueError, KeyError):
        return None


def _audio_args(video: Video, sound: str, measured: dict | None) -> list[str]:
    if not video.audio:
        return []
    if sound == "keep" or (sound == "even" and not measured):
        if video.audio in _COPY_AUDIO:
            return ["-map", "0:a:0", "-c:a", "copy"]
        return ["-map", "0:a:0", "-c:a", "aac", "-b:a", "192k"]
    chain = [_CLEAN] if sound == "clean" else []
    if measured:
        chain.append(f"loudnorm={_LOUD}:measured_I={measured['input_i']}:measured_TP={measured['input_tp']}"
                     f":measured_LRA={measured['input_lra']}:measured_thresh={measured['input_thresh']}"
                     f":offset={measured['target_offset']}:linear=true")
    chain.append("aresample=48000")
    return ["-map", "0:a:0", "-af", ",".join(chain), "-c:a", "aac", "-b:a", "192k"]


# ----------------------------------------------------------------- the whole picture, blurred sides

def fill_size(video: Video, aspect: str, short: int = SHORT_SIDE) -> tuple[int, int]:
    """The smallest frame of this shape that holds the whole picture at its own size, then made
    smaller to 1080 on its short side."""
    aw, ah, _ = ASPECTS[aspect]
    _, _, pw, ph = video.box()
    if pw * ah > ph * aw:  # the picture is wider than the shape: room above and below
        w, h = pw, pw * ah / aw
    else:
        w, h = ph * aw / ah, ph
    scale = min(1.0, short / min(w, h))
    return int(w * scale) // 2 * 2, int(h * scale) // 2 * 2


def _fill_graph(video: Video, aspect: str, short: int = SHORT_SIDE) -> str:
    ow, oh = fill_size(video, aspect, short)
    px, py, pw, ph = video.box()
    bw, bh = max(2, ow // 4 // 2 * 2), max(2, oh // 4 // 2 * 2)  # blur small: as good, much faster
    return (f"[0:v:0]crop={pw}:{ph}:{px}:{py},split[a][b];"
            f"[a]scale={bw}:{bh}:force_original_aspect_ratio=increase,crop={bw}:{bh},boxblur=12:2,"
            f"eq=brightness=-0.07,scale={ow}:{oh}[bg];"
            f"[b]scale={ow}:{oh}:force_original_aspect_ratio=decrease:flags=lanczos[fg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1[v]")


def output_name(src: Path, aspect: str) -> Path:
    tag = aspect.replace(":", "x")
    out = src.with_name(f"{src.stem} ({tag}).mp4")
    n = 2
    while out.exists():
        out = src.with_name(f"{src.stem} ({tag}) {n}.mp4")
        n += 1
    return out


def render(video: Video, aspect: str, path: list[Shot] | None, out: Path, progress=None,
           sound: str = "keep", measured: dict | None = None, caps=None, quality: str = "high") -> Path:
    """Make one version. `path`: where the window goes (from camera()); None for the whole
    picture over blurred sides. `caps`: captions to draw on it (see captions.py)."""
    tmp = out.with_name(out.stem + ".framing.mp4")
    with tempfile.TemporaryDirectory(prefix="o3in-frame-") as work:
        short, crf = QUALITIES.get(quality, QUALITIES["high"])[1:]
        ow, oh = fill_size(video, aspect, short) if path is None else output_size(video, aspect, short)
        # Files are named relative to the working folder, so no path needs escaping in filters.
        if path is None:
            graph = _fill_graph(video, aspect, short).replace("setsar=1[v]", "setsar=1[v0]")
        else:
            first = path[0]
            Path(work, "moves.txt").write_text(_commands(path), "utf-8")
            # Full colour first, so the window can move by single pixels ("exact"): with the usual
            # half-size colour it could only move in steps of two, which judders in slow pans.
            # The window changes size when it zooms, so it is always scaled to the output size.
            graph = (f"[0:v:0]format=yuv444p,sendcmd=f=moves.txt,crop=w={first.w}:h={first.h}:x={first.x}:y={first.y}:exact=1,"
                     f"scale={ow}:{oh}:flags=lanczos,format=yuv420p,setsar=1[v0]")
        extra_in = []
        if caps and _captions().libass():
            Path(work, "captions.ass").write_text(_captions().ass(caps, ow, oh), "utf-8")
            graph += ";[v0]ass=captions.ass[v]"
        elif caps:  # no libass in this ffmpeg: the captions as pictures, laid over in time
            extra_in = ["-f", "concat", "-safe", "0", "-i", _captions().pictures(caps, ow, oh, Path(work))]
            graph += (";[1:v]format=rgba,setpts=PTS-STARTPTS[c];"
                      "[v0][c]overlay=0:0:eof_action=repeat:format=auto,format=yuv420p[v]")
        else:
            graph += ";[v0]null[v]"
        video_args = [*extra_in, "-filter_complex", graph, "-map", "[v]"]
        cmd = [ffmpeg_path(), "-hide_banner", "-nostdin", "-y", "-i", str(video.path), *video_args,
               *_encoder(crf), *_audio_args(video, sound, measured), "-movflags", "+faststart", "-map_metadata", "0",
               "-progress", "pipe:1", "-nostats", "-v", "error", str(tmp)]
        proc = subprocess.Popen(cmd, cwd=work, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                encoding="utf-8", errors="replace", **runtime.no_window())
        for line in proc.stdout:
            if progress and line.startswith("out_time_us=") and video.duration:
                try:
                    progress(min(1.0, int(line.split("=", 1)[1]) / 1e6 / video.duration))
                except ValueError:
                    pass
        err = proc.stderr.read()
        if proc.wait() != 0:
            Path(tmp).unlink(missing_ok=True)
            raise ReframeError(f"ffmpeg couldn't make the {aspect} version: {err.strip()[-300:]}")
    os.replace(tmp, out)
    return out


def options(d: dict | None) -> dict:
    """Framing choices from outside (the app, the command line), checked: fit, sound, captions, quality."""
    d = d or {}
    return {"fit": d.get("fit") if d.get("fit") in FITS else "follow",
            "sound": d.get("sound") if d.get("sound") in SOUNDS else "keep",
            "captions": bool(d.get("captions")),
            "caption_language": _language(d.get("caption_language")),
            "caption_letters": d.get("caption_letters") if d.get("caption_letters") in ("native", "roman", "english") else "native",
            "quality": d.get("quality") if d.get("quality") in QUALITIES else "high"}


def reframe(src: Path | str, aspects: list[str], progress=None, fit: str = "follow",
            sound: str = "keep", captions: bool = False, stage=None, quality: str = "high",
            caption_language: str = "", caption_letters: str = "native") -> tuple[list[Path], list[str]]:
    """Make each shape of this video next to it, named like "Title (9x16).mp4".
    `fit`: "follow" (crop around the subject) or "blur" (the whole picture over blurred sides).
    `sound`: "keep", "even" or "clean" (see SOUNDS). `quality`: "high", "best" or "small" (see QUALITIES).
    `captions`: write what is said on the video, in time with the voice (whisper.cpp), and save
    them into the picture (no separate caption file). `caption_language`: a code like "hi", or ""
    to recognise it. `caption_letters`: "native", "roman" (Hinglish, Tinglish…) or "english".
    `stage(text)` says what is being done, for showing next to the progress.
    Returns the new files and notes (shapes skipped and why). `progress(0–1)` follows the work."""
    why = missing()
    if why:
        raise ReframeError(why)
    src = Path(src).resolve()  # ffmpeg runs in a working folder of its own
    aspects = [a for a in ASPECTS if a in aspects]
    if not aspects:
        raise ReframeError("Choose a shape: " + ", ".join(ASPECTS))
    fit = fit if fit in FITS else "follow"
    sound = sound if sound in SOUNDS else "keep"
    quality = quality if quality in QUALITIES else "high"
    stage = stage or (lambda text: None)
    stage("Looking at the video")
    video = probe(src)
    # Looking counts for one part, listening for two, each version for two.
    lead = 1 + (2 if captions else 0)
    share = 1 / (lead + 2 * len(aspects))
    report = (lambda done, part: progress(min(1.0, done + part * share))) if progress else (lambda *a: None)
    looks = look(video, lambda p: report(0, 0.8 * p))  # also finds black bars, so it comes first
    measured = measure_loudness(video, sound)
    notes, made = [], []
    caps = None
    if captions:
        caps, note = _caption(video, lambda p: report(share, 2 * p), stage, _language(caption_language), caption_letters)
        if note:
            notes.append(note)
    if fit == "follow" and not _faces_available():
        notes.append("Faces weren't looked for (OpenCV isn't installed); framing follows movement and detail.")
    if sound != "keep" and not video.audio:
        notes.append("The video has no sound to clean up.")
    for n, a in enumerate(aspects):
        if fits_already(video, a):
            notes.append(f"The video is already {a}, so it has no {a} copy.")
            continue
        start = share * (lead + 2 * n)
        stage(f"Making the {a} version")
        short = QUALITIES[quality][1]
        path = camera(looks, video, a, short) if fit == "follow" else None
        made.append(render(video, a, path, output_name(src, a), lambda p, s=start: report(s, 2 * p),
                           sound=sound, measured=measured, caps=caps, quality=quality))
    return made, notes


def _captions():
    from . import captions
    return captions


def _language(code) -> str:
    """A whisper language code, or "" (recognise it)."""
    code = str(code or "").strip().lower()
    return code if code.isalpha() and 2 <= len(code) <= 3 else ""


def _caption(video: Video, progress, stage, language: str = "", letters: str = "native"):
    """(captions to draw or None, a note or None). Captions only ever go into the picture."""
    from . import captions as cap
    why = cap.missing()
    if why:
        return None, why
    if not cap.can_draw():
        return None, "No captions: this ffmpeg can't draw them (no libass), and Pillow isn't installed to draw them instead."
    if not video.audio:
        return None, "The video has no sound, so it has no captions."
    try:
        stage("Listening for captions")
        words = cap.listen(video.path, video.duration, progress, language=language, letters=letters, stage=stage)
    except cap.CaptionError as e:
        return None, f"No captions: {e}"
    except Exception as e:  # noqa: BLE001 - e.g. a language whisper doesn't know
        return None, f"No captions: {e}"
    caps = cap.group(words)
    if not caps:
        return None, "No speech was heard, so there are no captions."
    return cap.drawable(caps)


def is_video(path: Path | str) -> bool:
    return Path(path).suffix.lower() in VIDEO_EXTS


__all__ = ["ASPECTS", "FITS", "SOUNDS", "ReframeError", "missing", "options", "reframe", "is_video", "probe", "camera",
           "crop_size", "output_size", "fill_size", "output_name", "look", "Look", "Shot", "Video"]
