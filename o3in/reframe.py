"""Auto framing: vertical, portrait, square or wide versions of a video that keep the subject in
the picture (Reels, Shorts, TikTok and the rest).

How it works:
1. Look at the video five times a second, small and in grey (ffmpeg decodes, numpy measures).
2. In each look, find what matters: faces first (YuNet, a small neural face finder
   that OpenCV runs, with each face followed from look to look); where no face can be seen, the
   whole person, or a moving thing such as a car, an animal or a ball (NanoDet); otherwise where
   things move and where the detail is, gently nudged towards
   the middle.
3. Split the video at its cuts. Each face and person is followed from look to look (where they
   are heading, allowing for the original camera's own panning). Within a shot the camera
   follows whoever is talking, singing or moving the most, with others beside them when they
   fit, never flicking back and forth, and cutting rather than sweeping when it changes to
   someone far away. It holds still while the subject stays near the middle and glides after it,
   easing in and out, with room ahead of where it looks or goes. No face is cut in half by the
   edge. The zoom follows the scene (closer on one face, wider for a group), slowly, and held
   shots get a slight push in.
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


def face_finder_name() -> str | None:
    """Which finders framing uses here, e.g. "YuNet faces, NanoDet people"; None without OpenCV."""
    find = _face_finder()
    if find is None:
        return None
    name = "YuNet faces" if find.__name__ == "find" else "Haar faces"
    return name + (", NanoDet people" if _person_finder() else "")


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
    ids: list[int] = field(default_factory=list)       # which face is which, the same across a shot
    turns: list[float] = field(default_factory=list)   # where each face looks (see Face.turn)
    acts: list[float] = field(default_factory=list)    # how much each face moves (talks, sings, turns)
    # Where no face can be seen: whole people, or where there are none, moving things (animals,
    # vehicles, balls…), with ids and how much each moves, as for faces.
    people: list[tuple[float, float, float, float]] = field(default_factory=list)
    people_ids: list[int] = field(default_factory=list)
    people_acts: list[float] = field(default_factory=list)
    # How fast each face (or person) crosses the picture, in pictures a second (+ to the right).
    vels: list[float] = field(default_factory=list)
    people_vels: list[float] = field(default_factory=list)
    pan: tuple[float, float] = (0.0, 0.0)  # how far the original camera moved since the look before


def _frames(video: Video, color: bool = False):
    """Grey frames, SAMPLE_FPS a second, SAMPLE_WIDTH across. With `color`, each comes with the
    same picture in colour at FACE_WIDTH across, for the face finder: (grey, colour)."""
    import numpy as np
    w = FACE_WIDTH if color else SAMPLE_WIDTH
    h = max(2, int(round(w * video.height / video.width / 2)) * 2)
    gw = SAMPLE_WIDTH
    gh = max(2, int(round(gw * video.height / video.width / 2)) * 2)
    proc = subprocess.Popen(
        [ffmpeg_path(), "-v", "error", "-nostdin", "-i", str(video.path), "-map", "0:v:0", "-an", "-sn",
         "-vf", f"fps={SAMPLE_FPS},scale={w}:{h}:flags=area", "-pix_fmt", "bgr24" if color else "gray",
         "-f", "rawvideo", "-"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **runtime.no_window())
    size = w * h * (3 if color else 1)
    if color:
        import cv2
    try:
        while True:
            buf = proc.stdout.read(size)
            if len(buf) < size:
                break
            if not color:
                yield np.frombuffer(buf, dtype=np.uint8).reshape(h, w), None
                continue
            bgr = np.frombuffer(buf, dtype=np.uint8).reshape(h, w, 3)
            gray = cv2.resize(cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY), (gw, gh), interpolation=cv2.INTER_AREA)
            yield gray, bgr
    finally:
        proc.stdout.close()
        proc.kill()
        proc.wait()


# The face finder is YuNet (MIT licence, by Shiqi Yu, from the OpenCV model zoo), a small neural
# network that OpenCV runs on its own: it finds faces turned to the side, small, half-lit or
# partly hidden that the old Haar finder missed, and also marks the eyes, nose and mouth. Without
# it (an OpenCV older than 4.8) the Haar finder is used.
FACE_MODEL = Path(__file__).resolve().parent / "models" / "face_detection_yunet_2023mar.onnx"
FACE_WIDTH = 640      # pixels across, for the face finder (it finds faces from about 10 pixels)
FACE_SCORE = 0.7      # how sure the finder must be


@dataclass
class Face:
    x: float          # the box, 0–1 of the picture
    y: float
    w: float
    h: float
    score: float = 1.0
    turn: float = 0.0  # where the face looks: -1 to the left of the picture … 1 to the right


def _turn(marks) -> float:
    """From the eyes and the nose: how far the head is turned. The nose sits off the middle of
    the eyes, towards where the face looks."""
    (rx, _), (lx, _), (nx, _) = marks[0], marks[1], marks[2]
    eyes = abs(lx - rx)
    if eyes < 1e-6:
        return 0.0
    return max(-1.0, min(1.0, (nx - (rx + lx) / 2) / eyes * 2.5))


def _face_finder():
    """A function from a colour picture (BGR) to the faces in it, or None without OpenCV."""
    try:
        import cv2
    except ImportError:
        return None
    if hasattr(cv2, "FaceDetectorYN") and FACE_MODEL.exists():
        try:
            net = cv2.FaceDetectorYN.create(str(FACE_MODEL), "", (FACE_WIDTH, FACE_WIDTH), FACE_SCORE, 0.3, 50)
        except cv2.error:
            net = None
        if net is not None:
            size = [None]

            def find(bgr) -> list[Face]:
                h, w = bgr.shape[:2]
                if size[0] != (w, h):
                    net.setInputSize((w, h))
                    size[0] = (w, h)
                _, found = net.detect(bgr)
                faces = []
                for f in (found if found is not None else []):
                    x, y, bw, bh = (float(v) for v in f[:4])
                    x0, y0 = max(0.0, x), max(0.0, y)
                    x1, y1 = min(float(w), x + bw), min(float(h), y + bh)
                    if x1 - x0 < 4 or y1 - y0 < 4:
                        continue
                    marks = [(float(f[4 + 2 * k]), float(f[5 + 2 * k])) for k in range(5)]
                    faces.append(Face(x0 / w, y0 / h, (x1 - x0) / w, (y1 - y0) / h, float(f[14]), _turn(marks)))
                return faces
            return find
    base = Path(cv2.data.haarcascades)
    front = cv2.CascadeClassifier(str(base / "haarcascade_frontalface_default.xml"))
    side = cv2.CascadeClassifier(str(base / "haarcascade_profileface.xml"))
    if front.empty():
        return None

    def find_haar(bgr) -> list[Face]:
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY) if bgr.ndim == 3 else bgr
        h, w = gray.shape
        small = max(14, int(w * 0.035))
        eq = cv2.equalizeHist(gray)
        boxes = list(front.detectMultiScale(eq, scaleFactor=1.1, minNeighbors=5, minSize=(small, small)))
        if not boxes and not side.empty():
            boxes = list(side.detectMultiScale(eq, scaleFactor=1.1, minNeighbors=5, minSize=(small, small)))
            flipped = side.detectMultiScale(eq[:, ::-1].copy(), scaleFactor=1.1, minNeighbors=5, minSize=(small, small))
            boxes += [(w - x - bw, y, bw, bh) for x, y, bw, bh in flipped]
        return [Face(x / w, y / h, bw / w, bh / h) for x, y, bw, bh in boxes]
    return find_haar


# Where no face can be seen (turned away, hidden by a hand, too small or too dark), the camera
# follows the whole person instead. The person finder is NanoDet-Plus (Apache 2.0, by RangiLyu,
# from the OpenCV model zoo), which finds the 80 kinds of thing in the COCO pictures; O3in keeps
# people and, where there are none, things that move on their own or get moved (vehicles, animals,
# balls, boards, kites), never furniture or other still things. Box decoding after the zoo's demo.
PERSON_MODEL = Path(__file__).resolve().parent / "models" / "object_detection_nanodet_2022nov.onnx"
PERSON_SCORE = 0.4
THING_SCORE = 0.55    # things must be surer than people: an arch is not a train
_NANODET_SIZE = 416
_NANODET_STRIDES = (8, 16, 32)
# COCO classes worth following: bicycle … boat, bird … giraffe, frisbee … surfboard (sports things).
_MOVERS = set(range(1, 9)) | set(range(14, 24)) | set(range(29, 38))


def _person_finder():
    """A function from a colour picture (BGR) to the people in it (boxes, 0–1), or None."""
    try:
        import cv2
        import numpy as np
    except ImportError:
        return None
    if not PERSON_MODEL.exists():
        return None
    try:
        net = cv2.dnn.readNet(str(PERSON_MODEL))
    except cv2.error:
        return None
    size = _NANODET_SIZE
    anchors = []
    for st in _NANODET_STRIDES:
        n = size // st
        xv, yv = np.meshgrid(np.arange(n) * st, np.arange(n) * st)
        anchors.append(np.column_stack((xv.ravel() + 0.5 * (st - 1), yv.ravel() + 0.5 * (st - 1))))
    mean = np.array([103.53, 116.28, 123.675], np.float32)
    std = np.array([57.375, 57.12, 58.395], np.float32)
    names = net.getUnconnectedOutLayersNames()

    def find(bgr) -> list[tuple[float, float, float, float]]:
        """People; where there are none, moving things."""
        h, w = bgr.shape[:2]
        scale = size / max(h, w)
        nw, nh = max(1, int(w * scale)), max(1, int(h * scale))
        top, left = (size - nh) // 2, (size - nw) // 2
        img = np.zeros((size, size, 3), np.uint8)
        img[top:top + nh, left:left + nw] = cv2.resize(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB), (nw, nh),
                                                       interpolation=cv2.INTER_AREA)
        net.setInput(cv2.dnn.blobFromImage((img.astype(np.float32) - mean) / std))
        outs = net.forward(names)
        boxes, scores, kinds = [], [], []
        for st, cls, reg, anc in zip(_NANODET_STRIDES, outs[::2], outs[1::2], anchors):
            cls = cls.reshape(-1, cls.shape[-1])
            kind, score = cls.argmax(1), cls.max(1)
            keep = ((kind == 0) & (score > PERSON_SCORE)) | (np.isin(kind, list(_MOVERS)) & (score > THING_SCORE))
            if not keep.any():
                continue
            e = np.exp(reg.reshape(-1, reg.shape[-1])[keep].reshape(-1, 8))
            d = ((e / e.sum(1, keepdims=True)) @ np.arange(8)).reshape(-1, 4) * st
            c = anc[keep]
            boxes.append(np.column_stack((c[:, 0] - d[:, 0], c[:, 1] - d[:, 1], c[:, 0] + d[:, 2], c[:, 1] + d[:, 3])))
            scores.append(score[keep])
            kinds.append(kind[keep])
        if not boxes:
            return []
        b, sc, kd = np.concatenate(boxes), np.concatenate(scores), np.concatenate(kinds)
        if (kd == 0).any():  # people come first: things only where there is nobody
            b, sc = b[kd == 0], sc[kd == 0]
        chosen = cv2.dnn.NMSBoxes(np.column_stack((b[:, :2], b[:, 2:] - b[:, :2])).tolist(), sc.tolist(),
                                  PERSON_SCORE, 0.6)
        found = []
        for i in np.array(chosen).ravel():
            x0, y0 = max(0.0, (b[i, 0] - left) / nw), max(0.0, (b[i, 1] - top) / nh)
            x1, y1 = min(1.0, (b[i, 2] - left) / nw), min(1.0, (b[i, 3] - top) / nh)
            if y1 - y0 >= 0.06 and x1 - x0 >= 0.02:  # big enough to matter
                found.append((float(x0), float(y0), float(x1 - x0), float(y1 - y0)))
        return found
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
            score += 1.5 * motion / (motion.mean() + 1e-3)
    ys, xs = np.mgrid[0:h, 0:w]
    middle = np.exp(-(((xs / w - 0.5) / 0.6) ** 2 + ((ys / h - 0.5) / 0.6) ** 2) / 2)  # a gentle pull only
    score *= middle
    top = score >= np.quantile(score, 0.95)
    weights = score[top]
    if weights.sum() <= 0:
        return 0.5, 0.5
    return float((xs[top] * weights).sum() / weights.sum() / w), float((ys[top] * weights).sum() / weights.sum() / h)


def _pan(gray, prev, np):
    """How far the whole picture slid since the look before (the original camera panning or
    tilting), in pixels, and the earlier picture moved by as much, so that what is left to see
    moving is what moves by itself. ((0, 0), prev) when it can't be told."""
    try:
        import cv2
    except ImportError:
        return (0.0, 0.0), prev
    (dx, dy), sure = cv2.phaseCorrelate(prev.astype(np.float32), gray.astype(np.float32))
    h, w = gray.shape
    if sure < 0.1 or abs(dx) > w / 4 or abs(dy) > h / 4 or math.hypot(dx, dy) < 0.5:
        return (0.0, 0.0), prev
    moved = cv2.warpAffine(prev, np.float32([[1, 0, dx], [0, 1, dy]]), (w, h), borderMode=cv2.BORDER_REPLICATE)
    return (float(dx), float(dy)), moved


def _activity(now, before, box, np) -> float:
    """How much the picture changed inside `box` since the look before, beyond how much the whole
    picture changed (the camera moving, the light changing): a face talking or a person dancing
    moves more than one standing still."""
    if now is None or before is None:
        return 0.0
    h, w = now.shape
    x0, y0 = int(box[0] * w), int(box[1] * h)
    x1, y1 = max(x0 + 1, int((box[0] + box[2]) * w)), max(y0 + 1, int((box[1] + box[3]) * h))
    inside = np.abs(now[y0:y1, x0:x1] - before[y0:y1, x0:x1])
    if not inside.size:
        return 0.0
    everywhere = float(np.median(np.abs(now[::4, ::4] - before[::4, ::4])))
    return max(0.0, float(inside.mean()) - everywhere)


def look(video: Video, progress=None) -> list[Look]:
    """Look through the whole video once. The same looks serve every shape."""
    import numpy as np
    find_faces = _face_finder()
    find_people = _person_finder() if find_faces else None
    looks: list[Look] = []
    prev = prev_small = None
    brightest_col = brightest_row = None
    expected = max(1, int(video.duration * SAMPLE_FPS))
    prev_fine = None
    for i, (gray, bgr) in enumerate(_frames(video, color=find_faces is not None)):
        small = gray[::8, ::8].astype(np.int16)
        cut = prev_small is not None and float(np.abs(small - prev_small).mean()) > 30
        pan, steady_prev = ((0.0, 0.0), None) if cut or prev is None else _pan(gray, prev, np)
        cx, cy = _interest(gray, steady_prev, np)
        found = find_faces(bgr) if find_faces else []
        people = find_people(bgr) if find_people and not found else []
        fine = None
        if bgr is not None:
            import cv2
            fine = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY).astype(np.int16)
        before = None if cut else prev_fine
        if before is not None and pan != (0.0, 0.0):  # the camera's own movement isn't the subject's
            k = fine.shape[1] / gray.shape[1]
            before = cv2.warpAffine(before.astype(np.float32), np.float32([[1, 0, pan[0] * k], [0, 1, pan[1] * k]]),
                                    (fine.shape[1], fine.shape[0]), borderMode=cv2.BORDER_REPLICATE).astype(np.int16)
        # A face's movement is measured on its lower half (the mouth: talking, singing).
        acts = [_activity(fine, before, (f.x, f.y + f.h * 0.5, f.w, f.h * 0.5), np) for f in found]
        looks.append(Look(i / SAMPLE_FPS, [(f.x, f.y, f.w, f.h) for f in found], cx, cy, cut or i == 0,
                          turns=[f.turn for f in found], acts=acts, people=people,
                          people_acts=[_activity(fine, before, b, np) for b in people],
                          pan=(pan[0] / gray.shape[1], pan[1] / gray.shape[0])))
        prev, prev_small, prev_fine = gray, small, fine
        col, row = gray.max(axis=0), gray.max(axis=1)
        brightest_col = col if brightest_col is None else np.maximum(brightest_col, col)
        brightest_row = row if brightest_row is None else np.maximum(brightest_row, row)
        if progress and i % 10 == 0:
            progress(min(1.0, i / expected))
    if not looks:
        raise ReframeError("ffmpeg couldn't read the video's pictures.")
    _track(looks)
    video.content = _without_bars(brightest_col, brightest_row, np)
    _into_picture(looks, video.content)
    _velocities(looks)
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
        lk.people = [((x - l) / w, (y - t) / h, pw / w, ph / h) for x, y, pw, ph in lk.people]


TRACK_GAP = SAMPLE_FPS  # a face missed for up to a second is still the same face
MIN_TRACK = 2           # looks: a face seen once only is usually a mistake (a pattern, a shadow)


def _track(looks: list[Look]) -> None:
    """Follow each face from look to look within a shot, the way InsightFace's video tools do: a
    face is the same one as a face in the looks just before it when it is near where that one was
    and about as big. Each face gets an id (Look.ids) that stays the same while it is on screen.
    Faces seen once only are dropped, and where a face was missed for a moment, its place either
    side fills the gap, so the camera neither loses it nor jumps to someone else. People (where no
    face could be seen) are followed the same way."""
    for lk in looks:
        if len(lk.turns) != len(lk.faces):
            lk.turns = [0.0] * len(lk.faces)
        if len(lk.acts) != len(lk.faces):
            lk.acts = [0.0] * len(lk.faces)
        if len(lk.people_acts) != len(lk.people):
            lk.people_acts = [0.0] * len(lk.people)
    cuts = [lk.cut for lk in looks]
    faces, ids, extra = _link([lk.faces for lk in looks],
                              [list(zip(lk.turns, lk.acts)) for lk in looks], cuts)
    people, people_ids, people_extra = _link([lk.people for lk in looks],
                                             [[(a,) for a in lk.people_acts] for lk in looks], cuts)
    for lk, f, i, e, p, pi, pe in zip(looks, faces, ids, extra, people, people_ids, people_extra):
        lk.faces, lk.ids, lk.turns, lk.acts = f, i, [x[0] for x in e], [x[1] for x in e]
        lk.people, lk.people_ids, lk.people_acts = p, pi, [x[0] for x in pe]


def _link(boxes: list[list[tuple]], extras: list[list[tuple]], cuts: list[bool]):
    """Ids for boxes seen look after look (see _track); returns the boxes, ids and extras, with
    boxes seen once dropped and short gaps filled in."""
    boxes = [list(b) for b in boxes]
    extras = [list(e) for e in extras]
    ids_all: list[list[int]] = []
    next_id = 0
    # id: (look number, box) where it was last seen, and how fast it was going (per look), so
    # that it is looked for where it is heading, not where it was: a fast runner stays themself.
    active: dict[int, tuple[int, tuple]] = {}
    speed: dict[int, tuple[float, float]] = {}
    for i, found in enumerate(boxes):
        if cuts[i]:
            active = {}
        pairs = []
        for j, f in enumerate(found):
            fx, fy = f[0] + f[2] / 2, f[1] + f[3] / 2
            for tid, (k, g) in active.items():
                if i - k > TRACK_GAP:
                    continue
                size = max(f[2], f[3], g[2], g[3])
                vx, vy = speed.get(tid, (0.0, 0.0))
                gx, gy = g[0] + g[2] / 2 + vx * (i - k), g[1] + g[3] / 2 + vy * (i - k)
                away = math.hypot(fx - gx, fy - gy) / max(size, 1e-6)
                grown = (f[2] * f[3]) / max(g[2] * g[3], 1e-9)
                if away < 1.0 + 0.25 * (i - k - 1) and 0.4 < grown < 2.5:
                    pairs.append((away, j, tid))
        ids: list = [None] * len(found)
        taken = set()
        for _, j, tid in sorted(pairs):
            if ids[j] is None and tid not in taken:
                ids[j] = tid
                taken.add(tid)
        for j, f in enumerate(found):
            if ids[j] is None:
                ids[j], next_id = next_id, next_id + 1
            if ids[j] in active:
                k, g = active[ids[j]]
                step = ((f[0] + f[2] / 2 - g[0] - g[2] / 2) / (i - k), (f[1] + f[3] / 2 - g[1] - g[3] / 2) / (i - k))
                old = speed.get(ids[j], step)
                speed[ids[j]] = (0.5 * old[0] + 0.5 * step[0], 0.5 * old[1] + 0.5 * step[1])
            active[ids[j]] = (i, f)
        ids_all.append(ids)

    seen: dict[int, list[int]] = {}
    for i, ids in enumerate(ids_all):
        for tid in ids:
            seen.setdefault(tid, []).append(i)
    for i, ids in enumerate(ids_all):
        keep = [j for j, tid in enumerate(ids) if len(seen[tid]) >= MIN_TRACK]
        boxes[i], extras[i], ids_all[i] = [boxes[i][j] for j in keep], [extras[i][j] for j in keep], [ids[j] for j in keep]
    for tid, where in seen.items():
        if len(where) < MIN_TRACK:
            continue
        for a, b in zip(where, where[1:]):
            if b - a < 2:
                continue
            fa, fb = ids_all[a].index(tid), ids_all[b].index(tid)
            box_a, box_b, ex_a, ex_b = boxes[a][fa], boxes[b][fb], extras[a][fa], extras[b][fb]
            for i in range(a + 1, b):
                f = (i - a) / (b - a)
                boxes[i].append(tuple(p + f * (q - p) for p, q in zip(box_a, box_b)))
                extras[i].append(tuple(p + f * (q - p) for p, q in zip(ex_a, ex_b)))
                ids_all[i].append(tid)
    return boxes, ids_all, extras


def _velocities(looks: list[Look]) -> None:
    """How fast each face and person crosses the picture (pictures a second, + to the right), from
    where it is half a second before and after, within its shot."""
    for faces_of, ids_of, out in (("faces", "ids", "vels"), ("people", "people_ids", "people_vels")):
        where: dict[tuple[int, int], float] = {}
        shot = 0
        shots = []
        for i, lk in enumerate(looks):
            shot += lk.cut
            shots.append(shot)
            for b, tid in zip(getattr(lk, faces_of), getattr(lk, ids_of)):
                where[i, tid] = b[0] + b[2] / 2
        half = max(1, SAMPLE_FPS // 2)
        for i, lk in enumerate(looks):
            vels = []
            for tid in getattr(lk, ids_of):
                a = next((k for k in range(i - half, i) if (k, tid) in where and k >= 0 and shots[k] == shots[i]), i)
                b = next((k for k in range(i + half, i, -1) if (k, tid) in where and k < len(looks) and shots[k] == shots[i]), i)
                vels.append((where[b, tid] - where[a, tid]) * SAMPLE_FPS / (b - a) if b > a else 0.0)
            setattr(lk, out, vels)


def _main_face(shot: list[Look], people: bool = False):
    """The id of the face (or person) the shot is about: the one on screen the longest, big and
    near the middle."""
    weight = _weights(shot, people)
    return max(weight, key=weight.get) if weight else None


SWITCH_AFTER = SAMPLE_FPS        # looks someone else must be clearly the one to watch before the camera goes
STAY_AT_LEAST = 2 * SAMPLE_FPS   # looks the camera stays with whoever it follows, at least
CUT_AWAY = 0.5                   # a move further than this much of the window is a cut, not a glide


def _leads(shot: list[Look], people: bool = False) -> list:
    """Who the camera follows in each look of a shot (an id, or None). Not one face for the whole
    shot: whoever is talking, singing or moving the most, if they are big enough to matter, with
    some loyalty to whoever the shot is mostly about. Like an editor, it never flicks back and
    forth: someone else must be clearly more worth watching for a second, and the camera stays
    with each person for two seconds at least."""
    def parts(lk):
        return (lk.people, lk.people_ids, lk.people_acts) if people else (lk.faces, lk.ids, lk.acts)
    raw: dict[int, dict[int, float]] = {}
    for i, lk in enumerate(shot):
        boxes, ids, acts = parts(lk)
        acts = acts if len(acts) == len(ids) else [0.0] * len(ids)
        for tid, act in zip(ids, acts):
            raw.setdefault(tid, {})[i] = act
    smooth: dict[tuple[int, int], float] = {}
    for tid, seen in raw.items():  # over a second either side: one word is not a conversation
        for i in seen:
            near = [seen[k] for k in range(i - SAMPLE_FPS, i + SAMPLE_FPS + 1) if k in seen]
            smooth[i, tid] = sum(near) / len(near)
    most = max(smooth.values(), default=0.0)
    lasting = _weights(shot, people)
    top = max(lasting.values(), default=1.0) or 1.0

    def worth(i, box, tid):
        size = math.sqrt(box[2] * box[3])
        middle = 1 - min(1.0, abs(box[0] + box[2] / 2 - 0.5) * 2) * 0.5
        act = smooth[i, tid] / most if most > 0.5 else 0.0  # nobody moves: size and place decide
        return size * middle * (0.3 + act) * (0.6 + 0.4 * lasting[tid] / top)

    out: list = []
    current, better, since = None, 0, STAY_AT_LEAST
    for i, lk in enumerate(shot):
        boxes, ids, _ = parts(lk)
        since += 1
        if ids:
            score = {tid: worth(i, b, tid) for b, tid in zip(boxes, ids)}
            best = max(score, key=score.get)
            if current not in score:            # gone from the picture: follow the next best now
                current, better, since = best, 0, 0
            elif best != current and score[best] > 1.5 * score[current]:
                better += 1
                if better >= SWITCH_AFTER and since >= STAY_AT_LEAST:
                    current, better, since = best, 0, 0
            else:
                better = 0
        out.append(current)
    return out


def _weights(shot: list[Look], people: bool = False) -> dict[int, float]:
    weight: dict[int, float] = {}
    for lk in shot:
        for f, tid in zip(*((lk.people, lk.people_ids) if people else (lk.faces, lk.ids))):
            middle = 1 - min(1.0, abs(f[0] + f[2] / 2 - 0.5) * 2) * 0.5
            weight[tid] = weight.get(tid, 0.0) + math.sqrt(f[2] * f[3]) * middle
    return weight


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
LEAD_ROOM = 0.12      # a face turned fully to one side sits this much of the window off the middle
MOVE_ROOM = 0.15      # a subject crossing the window quickly sits this much off the middle, behind
PUSH_IN = 1.06        # in a held shot of a face or person, the camera creeps this much closer…
PUSH_AFTER = 2.5      # …in shots (or stretches between cuts) at least this many seconds long
SHARPNESS = 0.8       # never zoom so far that the window is smaller than 80% of the output


@dataclass
class Shot:
    t: float      # seconds
    x: int        # the window's top-left corner and size, in the video's pixels
    y: int
    w: int
    h: int


def _faces_target(lk: Look, fw: float, fh: float, zmax: float, main=None):
    """(x, y, zoom) for the faces in this look, or None. See _faces_aim."""
    aim = _faces_aim(lk, fw, fh, zmax, main)
    return aim and aim[:3]


def _faces_aim(lk: Look, fw: float, fh: float, zmax: float, main=None):
    """(x, y, zoom, keep_from, keep_to) for the faces in this look, or None. x, y: the window's
    middle (0–1); keep_from…keep_to: what must stay in the picture across (the faces followed).
    `main` (whoever the camera follows now) leads when it is on screen; others of about its size
    join it if they fit. A face alone gets room in front of it, on the side it looks to."""
    if not lk.faces:
        return None
    ids = lk.ids if len(lk.ids) == len(lk.faces) else [None] * len(lk.faces)
    turns = lk.turns if len(lk.turns) == len(lk.faces) else [0.0] * len(lk.faces)
    lead = ids.index(main) if main is not None and main in ids else \
        max(range(len(lk.faces)), key=lambda j: lk.faces[j][2] * lk.faces[j][3])
    biggest = lk.faces[lead]
    # Others about as big join the lead, nearest first, while they all fit in the window.
    group = [biggest]
    others = sorted((f for j, f in enumerate(lk.faces) if j != lead and f[2] * f[3] >= 0.4 * biggest[2] * biggest[3]),
                    key=lambda f: abs(f[0] - biggest[0]))
    for f in others:
        if max(g[0] + g[2] for g in group + [f]) - min(g[0] for g in group + [f]) <= fw * 0.9:
            group.append(f)
    left, right = min(f[0] for f in group), max(f[0] + f[2] for f in group)
    top, bottom = min(f[1] for f in group), max(f[1] + f[3] for f in group)
    face_h = max(f[3] for f in group)
    zoom = FACE_SHARE * fh / max(face_h, 1e-3)              # the face fills about FACE_SHARE…
    zoom = min(zoom, fw / max((right - left) * 1.6, 1e-3))   # …with room around the whole group
    zoom = min(max(zoom, 1.0), zmax)
    x = (left + right) / 2
    if len(group) == 1:
        vels = lk.vels if len(lk.vels) == len(lk.faces) else [0.0] * len(lk.faces)
        x += _room(turns[lead], vels[lead], fw / zoom)
    # No face cut in half by the edge: each is wholly in or wholly out.
    x = _uncut(x, fw / zoom, [(f[0], f[0] + f[2]) for f in lk.faces], (left, right))
    # Faces sit a little above the middle, with room for the shoulders below.
    y = (top + bottom) / 2 + 0.12 * fh / zoom
    y = _uncut(y, fh / zoom, [(f[1], f[1] + f[3]) for f in lk.faces], (top, bottom))
    return x, y, zoom, left, right


def _room(turn: float, vel: float, ww: float) -> float:
    """How far to put the window's middle ahead of a subject (0–1 of the picture): room on the
    side it looks to, or more, on the side it is going to, so the camera is never chasing it.
    `vel` in pictures a second; crossing 60% of the window in a second earns all of MOVE_ROOM."""
    look = LEAD_ROOM * turn * ww
    go = MOVE_ROOM * max(-1.0, min(1.0, vel / (0.6 * ww))) * ww
    return go if abs(go) > abs(look) else look


def _uncut(c: float, size: float, spans: list[tuple[float, float]], keep: tuple[float, float],
           edge: float = 0.01) -> float:
    """Where to put the middle of a window `size` long (along one side of the picture, 0–1) near
    `c`, so that no span (a face) is cut by its edges: each is wholly in or wholly out, and `keep`
    (the faces the camera follows) stays wholly in. The least move that does it; if none does,
    `keep` wins."""
    if size >= 1:
        return 0.5
    lo = max(size / 2, keep[1] - size / 2 + edge)
    hi = min(1 - size / 2, keep[0] + size / 2 - edge)
    if lo > hi:  # what must stay is wider than the window: its middle, then
        return min(max((keep[0] + keep[1]) / 2, size / 2), 1 - size / 2)
    c = min(max(c, lo), hi)
    spans = [(a, b) for a, b in spans if b - a >= 0.01]

    def cuts(m):
        return sum(1 for a, b in spans if a < m - size / 2 < b or a < m + size / 2 < b)
    options = [c]
    for a, b in spans:
        options += [b - size / 2 + edge, a + size / 2 - edge,   # wholly in, at either edge
                    a - size / 2 - edge, b + size / 2 + edge]   # wholly out, on either side
    options = [m for m in options if lo <= m <= hi]
    return min(options, key=lambda m: (cuts(m), abs(m - c)))


PERSON_SHARE = 0.85   # zoom until the person is about this much of the picture's height


def _person_target(lk: Look, fw: float, fh: float, zmax: float, main=None):
    """(x, y, zoom) for the person this look is about, when no face can be seen, or None."""
    aim = _person_aim(lk, fw, fh, zmax, main)
    return aim and aim[:3]


def _person_aim(lk: Look, fw: float, fh: float, zmax: float, main=None):
    """As _faces_aim, for the person this look is about, when no face can be seen. The window
    keeps the head in, near the top, rather than the middle of the body."""
    if not lk.people:
        return None
    ids = lk.people_ids if len(lk.people_ids) == len(lk.people) else [None] * len(lk.people)
    lead = ids.index(main) if main is not None and main in ids else \
        max(range(len(lk.people)), key=lambda j: lk.people[j][2] * lk.people[j][3])
    x, y, w, h = lk.people[lead]
    zoom = PERSON_SHARE * fh / max(h, 1e-3)              # the person fills about PERSON_SHARE…
    zoom = min(zoom, fw / max(w * 1.3, 1e-3))            # …with room either side
    zoom = min(max(zoom, 1.0), zmax)
    ww, wh = fw / zoom, fh / zoom
    # The middle of the body (where the head usually is) stays in, others aren't cut in half.
    core = (x + w / 2 - min(w, ww * 0.8) / 2, x + w / 2 + min(w, ww * 0.8) / 2)
    vels = lk.people_vels if len(lk.people_vels) == len(lk.people) else [0.0] * len(lk.people)
    ahead = _room(0.0, vels[lead], ww)
    core = (min(core[0], core[0] + ahead), max(core[1], core[1] + ahead)) if abs(ahead) < ww * 0.2 else core
    cx = _uncut(x + w / 2 + ahead, ww, [(b[0], b[0] + b[2]) for j, b in enumerate(lk.people) if j != lead], core)
    return cx, min(y + h / 2, y + 0.4 * wh), zoom, core[0], core[1]


def _steady(values: list[float], span: int) -> list[float]:
    """A running median over `span` looks: keeps real movement, drops one-off flickers."""
    if span < 2 or len(values) < 3:
        return list(values)
    half, out = span // 2, []
    for i in range(len(values)):
        win = sorted(values[max(0, i - half):i + half + 1])
        out.append(win[len(win) // 2])
    return out


def _hold(targets: list[float], dead, confirm: int, rest: int = 0) -> list[float]:
    """Stay put while the target is within `dead` of where the camera is; when it has been
    outside for `confirm` looks in a row, move to where it is heading. After a move, stay put for
    at least `rest` looks, so the camera never keeps re-framing. `dead` may differ look by look
    (a list): a closer window must follow more closely."""
    deads = dead if isinstance(dead, list) else [dead] * len(targets)
    ordered = sorted(targets[:SAMPLE_FPS])
    goal = ordered[len(ordered) // 2]
    out, outside, since = [], 0, rest
    for i, t in enumerate(targets):
        outside = outside + 1 if abs(t - goal) > deads[i] else 0
        since += 1
        if outside >= confirm and since >= rest:
            ahead = sorted(targets[i:i + SAMPLE_FPS])
            goal, outside, since = ahead[len(ahead) // 2], 0, 0
        out.append(goal)
    return out


def _ease(f: float) -> float:
    """0 to 1, starting and ending gently."""
    f = min(max(f, 0.0), 1.0)
    return f * f * (3 - 2 * f)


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
        leads, people_leads = _leads(shot), _leads(shot, people=True)
        faces = [_faces_aim(lk, fw, fh, zmax, lead) or _person_aim(lk, fw, fh, zmax, person)
                 for lk, lead, person in zip(shot, leads, people_leads)]
        if any(faces):
            targets = _fill_gaps(faces)  # faces (or, where none can be seen, people) lead the shot
        else:
            targets = [(lk.cx, lk.cy, 1.0, lk.cx, lk.cx) for lk in shot]
        # The zoom follows the scene: closer on one face, wider for a group or the action, but
        # slowly and only for a clear change (more than a fifth), so the picture never "breathes".
        zs = _hold(_steady([math.log(t[2]) for t in targets], 2 * SAMPLE_FPS), dead=math.log(1.2),
                   confirm=SAMPLE_FPS, rest=2 * SAMPLE_FPS)
        span = SAMPLE_FPS if any(faces) else 2 * SAMPLE_FPS  # the action flickers more than faces
        rest = int(1.5 * SAMPLE_FPS)
        xs = _hold(_steady([t[0] for t in targets], span), confirm=SAMPLE_FPS // 2 + 1, rest=rest,
                   dead=[(0.14 if any(faces) else 0.16) * fw / math.exp(z) for z in zs])
        ys = _hold(_steady([t[1] for t in targets], span), confirm=SAMPLE_FPS // 2 + 1, rest=rest,
                   dead=[(0.1 if any(faces) else 0.16) * fh / math.exp(z) for z in zs])
        if any(faces):  # where the camera holds still, still no face cut in half
            xs = [_uncut(x, fw / math.exp(z), [(f[0], f[0] + f[2]) for f in lk.faces] or
                         [(b[0], b[0] + b[2]) for b in lk.people], (t[3], t[4]))
                  for x, z, lk, t in zip(xs, zs, shot, targets)]
            # …settled the same way, so the camera doesn't twitch between two places.
            xs = _hold(_steady(xs, 2 * SAMPLE_FPS), confirm=SAMPLE_FPS // 2 + 1, rest=rest,
                       dead=[0.05 * fw / math.exp(z) for z in zs])
        # Where the camera would travel far (now it follows someone across the picture), cut to
        # them, as an editor would, instead of a long sweep over everything in between.
        breaks = [i for i in range(1, len(xs)) if abs(xs[i] - xs[i - 1]) > CUT_AWAY * fw]
        # From looks (5 a second) to camera positions (up to 30 a second), then glide.
        t0 = shot[0].t
        t1 = shots[n + 1][0].t if n + 1 < len(shots) else shot[-1].t + 1 / SAMPLE_FPS
        times = [t0 + k / rate for k in range(max(1, round((t1 - t0) * rate)))]
        at = lambda seq, t: seq[min(len(seq) - 1, int((t - t0) * SAMPLE_FPS))]  # noqa: E731
        dt = 1 / rate
        # Slow springs: a move across the window takes about a second and a half.
        part = [sum(1 for b in breaks if b <= int((t - t0) * SAMPLE_FPS)) for t in times]
        gx, gy, gz = [], [], []
        for k in range(len(breaks) + 1):
            ts = [t for t, p in zip(times, part) if p == k]
            gx += _glide([at(xs, t) for t in ts], 2.4, dt)
            gy += _glide([at(ys, t) for t in ts], 2.0, dt)
            pz = _glide([at(zs, t) for t in ts], 1.2, dt)  # zooming is gentler still
            if any(faces) and ts and ts[-1] - ts[0] >= PUSH_AFTER:
                # A slow push in, like a camera on a dolly creeping closer: eased in and out,
                # a few percent over the whole stretch, never past what stays sharp.
                span_t = ts[-1] - ts[0]
                pz = [min(z + math.log(PUSH_IN) * _ease((t - ts[0]) / span_t), math.log(zmax))
                      if z < math.log(zmax) else z for z, t in zip(pz, ts)]
            gz += pz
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
