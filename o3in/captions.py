"""Auto captions: what is said in a video, written on it in time with the voice, the way Reels,
Shorts and TikTok show it: a few words at a time, the word being spoken lit up.

Speech is turned into text on this computer by whisper.cpp (through pywhispercpp). Its speech
models are downloaded once, when first needed, from the whisper.cpp project's own page, and
checked against their published checksums. Nothing else leaves the computer.

Languages: English is heard by the "small" model, which is quick. Other languages (Hindi,
Telugu, Tamil, Spanish…) need the much better "large-v3-turbo" model: the small one mishears
them badly. Captions can be written in the language's own letters, in English letters the way
people type in chats (Hinglish, Tinglish; see romanize.py), or translated into English (the
small model translates better than turbo, which was not trained to).

The words are drawn into the framed versions, never kept as a separate file. With an ffmpeg that
has libass (the one O3in ships), its "ass" filter draws them. Many other ffmpeg builds (Homebrew's,
for one) have no libass and no text drawing at all, so there O3in draws each caption as a
transparent picture with Pillow and ffmpeg lays the pictures over the video in time ("overlay",
which every ffmpeg has). Both look the same: bold white words, dark edge, the spoken word yellow.
"""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
import sys
import threading
from dataclasses import dataclass
from pathlib import Path

from . import runtime
from .config import data_dir
from .merge import ffmpeg_path

# The multilingual "small" model, quantised: good with English names and fast speech, about 190 MB.
MODEL = {
    "name": "ggml-small-q5_1.bin",
    "url": "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-small-q5_1.bin",
    "sha256": "ae85e4a935d7a567bd102fe55afc16bb595bdb618e11b2fc7591bc08120411bb",
    "size": 190085487,
}
# large-v3-turbo, quantised: for every language but English, about 574 MB.
TURBO = {
    "name": "ggml-large-v3-turbo-q5_0.bin",
    "url": "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large-v3-turbo-q5_0.bin",
    "sha256": "394221709cd5ad1f40c46e6031ca61bce88931e6e088c188294c6d5a55ffa7e2",
    "size": 574041195,
}
MODELS = {"small": MODEL, "turbo": TURBO}

# Languages offered by name (whisper knows about 100; any of their codes works on the command line).
LANGUAGES = {
    "": "Recognise it", "en": "English", "hi": "Hindi", "te": "Telugu", "ta": "Tamil", "kn": "Kannada",
    "ml": "Malayalam", "mr": "Marathi", "bn": "Bengali", "gu": "Gujarati", "pa": "Punjabi", "ur": "Urdu",
    "ne": "Nepali", "si": "Sinhala", "es": "Spanish", "fr": "French", "de": "German", "pt": "Portuguese",
    "it": "Italian", "ru": "Russian", "tr": "Turkish", "ar": "Arabic", "fa": "Persian", "id": "Indonesian",
    "ms": "Malay", "tl": "Filipino", "vi": "Vietnamese", "th": "Thai", "zh": "Chinese", "ja": "Japanese",
    "ko": "Korean",
}
# How the words are written.
LETTERS = {
    "native": "In the language's own letters",
    "roman": "In English letters (Hinglish, Tinglish…)",
    "english": "Translated into English",
}
SAMPLE_RATE = 16000  # what whisper listens at

# How words become captions.
PAUSE = 0.6          # a silence this long (seconds) starts a new caption
MAX_WORDS = 4        # a caption holds at most this many words…
MAX_CHARS = 24       # …and this many letters
MAX_SECONDS = 2.6    # …and lasts at most this long
HOLD = 0.35          # a caption stays this long after its last word (unless the next one starts)


class CaptionError(Exception):
    pass


def missing() -> str | None:
    """Why captions can't be made here, or None when they can."""
    try:
        import pywhispercpp.model  # noqa: F401
    except ImportError:
        return "Captions need whisper.cpp (pip install pywhispercpp)."
    if not ffmpeg_path():
        return "Captions need ffmpeg."
    return None


def can_draw() -> bool:
    """Whether captions can be drawn on the picture here: with ffmpeg's libass, or with Pillow."""
    return libass() or pillow()


def pillow() -> bool:
    try:
        from PIL import Image, ImageDraw, ImageFont  # noqa: F401
        return True
    except ImportError:
        return False


def how_drawn() -> str | None:
    """"libass", "pictures" (Pillow) or None (can't be drawn here)."""
    return "libass" if libass() else "pictures" if pillow() else None


def libass() -> bool:
    """Whether this ffmpeg can draw captions itself (it was built with libass)."""
    try:
        out = subprocess.run([ffmpeg_path(), "-hide_banner", "-filters"], capture_output=True, text=True,
                             encoding="utf-8", errors="replace", timeout=30, **runtime.no_window()).stdout
    except (OSError, subprocess.SubprocessError, TypeError):
        return False
    return any(line.split()[1:2] == ["ass"] for line in out.splitlines() if line.strip())


# ----------------------------------------------------------------- the speech model

def model_path(which: str = "small") -> Path:
    return data_dir() / "models" / MODELS[which]["name"]


def model_ready(which: str = "small") -> bool:
    p = model_path(which)
    return p.is_file() and p.stat().st_size == MODELS[which]["size"]


def model_for(language: str, letters: str = "native") -> str:
    """Which model hears this: "small" for English and for translating, "turbo" for the rest.
    `language` "" (recognise it) is decided after listening to the start."""
    return "small" if letters == "english" or language == "en" else "turbo"


_model_lock = threading.Lock()


def ensure_model(progress=None, which: str = "small") -> Path:
    """Download a speech model once. `progress(0–1)` follows the download."""
    MODEL = MODELS[which]  # noqa: N806 - the chosen one
    with _model_lock:
        if model_ready(which):
            return model_path(which)
        from .update import _open
        dest = model_path(which)
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_name(dest.name + ".part")
        h, done = hashlib.sha256(), 0
        try:
            with _open(MODEL["url"], timeout=60) as r, part.open("wb") as f:
                while chunk := r.read(1 << 20):
                    f.write(chunk)
                    h.update(chunk)
                    done += len(chunk)
                    if progress:
                        progress(min(1.0, done / MODEL["size"]))
        except OSError as e:
            part.unlink(missing_ok=True)
            raise CaptionError(f"The speech model couldn't be downloaded: {e}") from None
        if h.hexdigest() != MODEL["sha256"]:
            part.unlink(missing_ok=True)
            raise CaptionError("The speech model download didn't match its published checksum.")
        os.replace(part, dest)
        return dest


# ----------------------------------------------------------------- listening

@dataclass
class Word:
    text: str
    start: float  # seconds
    end: float


@dataclass
class Caption:
    words: list[Word]
    start: float
    end: float

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.words)


def _sound(path: Path, duration: float):
    """The first sound track as whisper wants it: 16 kHz, one channel, float samples."""
    import numpy as np
    proc = subprocess.run([ffmpeg_path(), "-v", "error", "-nostdin", "-i", str(path), "-map", "0:a:0", "-vn",
                           "-ac", "1", "-ar", str(SAMPLE_RATE), "-f", "f32le", "-"],
                          capture_output=True, timeout=max(600, int(duration * 2)), **runtime.no_window())
    if proc.returncode != 0 or not proc.stdout:
        raise CaptionError("ffmpeg couldn't read the video's sound.")
    return np.frombuffer(proc.stdout, dtype=np.float32).copy()


_loaded: dict = {}


def _whisper(which: str = "small"):
    """The model, loaded once. Only one is kept in memory: turbo alone takes about 1 GB."""
    if which not in _loaded:
        from pywhispercpp.model import Model
        _loaded.clear()
        _loaded[which] = Model(str(model_path(which)), redirect_whispercpp_logs_to=os.devnull,
                               n_threads=max(1, min(8, (os.cpu_count() or 4) - 1)))
    return _loaded[which]


def _get_model(which: str, progress, stage) -> None:
    if not model_ready(which):
        if stage:
            stage(f"Downloading the speech model ({MODELS[which]['size'] // 1_000_000} MB, only this once)")
        ensure_model(progress, which)


def _speech(text: str) -> bool:
    return bool(text) and not (text[0] in "[(" and text[-1] in "])") and set(text) != {"\ufffd"}


def _words_by_word(segments) -> list[Word]:
    """Word by word, each with its own time (English and translations: one word, one piece)."""
    words: list[Word] = []
    for s in segments:
        text = (s.text or "").strip()
        if not _speech(text):
            continue  # [Music], (applause): not speech
        start, end = s.t0 / 100, s.t1 / 100
        if words and text[0] in ".,!?;:'’" and len(text) <= 3:  # punctuation split off a word
            words[-1].text += text
            words[-1].end = max(words[-1].end, end)
            continue
        words.append(Word(text, start, max(end, start + 0.05)))
    return words


_CJK = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")


def _words_by_sentence(segments) -> list[Word]:
    """Sentences, split into words, each word given a share of the sentence's time by its length.
    Other scripts can't be heard word by word: a letter of Hindi or Telugu is several of
    whisper's pieces, and one piece alone is broken text."""
    words: list[Word] = []
    for s in segments:
        text = (s.text or "").replace("\ufffd", "").strip()
        if not _speech(text):
            continue
        parts = text.split()
        if len(parts) == 1 and len(text) > 8 and _CJK.search(text):  # Chinese, Japanese: no spaces
            parts = [text[k:k + 6] for k in range(0, len(text), 6)]
        start, end = s.t0 / 100, max(s.t1 / 100, s.t0 / 100 + 0.1 * len(parts))
        weights = [len(w) + 2 for w in parts]
        t = start
        for w, n in zip(parts, weights):
            d = (end - start) * n / sum(weights)
            words.append(Word(w, t, t + d))
            t += d
    return words


def listen(path: Path | str, duration: float = 0.0, progress=None, language: str = "",
           letters: str = "native", stage=None) -> list[Word]:
    """What is said. `language`: a code like "hi", or "" to recognise it. `letters`: "native",
    "roman" (English letters, see romanize.py) or "english" (translated). `stage(text)` says
    when a model is being downloaded."""
    letters = letters if letters in LETTERS else "native"
    report = (lambda p: progress(p)) if progress else (lambda p: None)
    samples = _sound(Path(path), duration)
    total = len(samples) / SAMPLE_RATE or 1.0
    if not language and letters != "english":
        _get_model("small", lambda p: report(0.25 * p), stage)
        with _model_lock:  # the start is enough to tell (the small model tells as well as turbo)
            language = _whisper("small").auto_detect_language(samples)[0][0]
    which = model_for(language, letters)
    _get_model(which, lambda p: report(0.25 * p), stage)
    if stage:
        stage("Listening for captions")

    def heard(segment):
        report(0.3 + 0.7 * min(1.0, segment.t1 / 100 / total))

    by_word = which == "small"
    with _model_lock:  # one transcription at a time: it uses every core
        segments = _whisper(which).transcribe(
            samples, language=language, translate=letters == "english", token_timestamps=by_word,
            max_len=1 if by_word else 0, split_on_word=True, print_progress=False, print_realtime=False,
            new_segment_callback=heard)
    words = _words_by_word(segments) if by_word else _words_by_sentence(segments)
    if letters == "roman":
        from .romanize import romanize
        for w in words:
            w.text = romanize(w.text)
    return words


def group(words: list[Word]) -> list[Caption]:
    """Short captions: a new one at the end of a sentence, at a pause, or when one gets long."""
    caps: list[Caption] = []
    for w in words:
        cur = caps[-1] if caps else None
        if cur is not None:
            last = cur.words[-1]
            full = (len(cur.words) >= MAX_WORDS or len(cur.text) + 1 + len(w.text) > MAX_CHARS
                    or w.end - cur.start > MAX_SECONDS)
            clause = last.text[-1:] in ",;:" and len(cur.words) >= 2  # a comma is a good place to turn
            if not (full or clause or w.start - last.end >= PAUSE or last.text[-1:] in ".?!…"):
                cur.words.append(w)
                cur.end = w.end
                continue
        caps.append(Caption([w], w.start, w.end))
    for a, b in zip(caps, caps[1:] + [None]):
        a.end = min(a.end + HOLD, b.start) if b else a.end + HOLD
    return caps


# ----------------------------------------------------------------- writing

def _clock(t: float, sep: str = ",") -> str:
    ms = int(round(max(t, 0) * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d}{sep}{ms % 1000:03d}"


def srt(caps: list[Caption]) -> str:
    return "".join(f"{n}\n{_clock(c.start)} --> {_clock(c.end)}\n{c.text}\n\n" for n, c in enumerate(caps, 1))


def _ass_clock(t: float) -> str:
    cs = int(round(max(t, 0) * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def _ass_text(s: str) -> str:
    return s.replace("\\", "⧵").replace("{", "(").replace("}", ")").replace("\n", " ")


# Per shape: (letter size as a share of the width, space below as a share of the height).
# Tall Reels/Shorts/TikTok keep captions above the apps' buttons and descriptions; feed posts
# (4:5, 1:1) and wide videos have nothing over them, so captions sit lower.
_LAYOUT = ((0.7, 0.068, 0.2), (0.9, 0.062, 0.12), (1.2, 0.056, 0.1), (99, 0.036, 0.08))
SIDE = 0.09  # room left and right, as a share of the width
LETTER = 0.56  # how wide a bold letter is, roughly, as a share of its size


def caption_layout(width: int, height: int) -> tuple[int, int, int]:
    """Letter size, space below and room at the sides, in pixels, for a picture of this size.
    Sized to the picture's own shape, and never so big that a caption needs more than 2 lines."""
    shape = width / max(height, 1)
    share, below = next((sh, b) for top, sh, b in _LAYOUT if shape < top)
    side = round(width * SIDE)
    fits = 2 * (width - 2 * side) / (LETTER * MAX_CHARS)  # MAX_CHARS letters on 2 lines
    size = max(12, round(min(width * share, fits)))
    return size, round(height * below), side


# Fonts with letters of each script, by name for libass and as files for Pillow, best first.
# (file, index in a .ttc collection: the bold face).
_MAC, _SUP, _WIN = "/System/Library/Fonts/", "/System/Library/Fonts/Supplemental/", "C:/Windows/Fonts/"
_NOTO = ["/usr/share/fonts/truetype/noto/", "/usr/share/fonts/noto/", "/usr/share/fonts/google-noto/",
         "/usr/share/fonts/opentype/noto/"]


def _noto(name: str) -> list[tuple[str, int]]:
    return [(d + name, 0) for d in _NOTO]


SCRIPT_FONTS = {
    "devanagari": (["Kohinoor Devanagari", "Nirmala UI", "Noto Sans Devanagari"],
                   [(_MAC + "Kohinoor.ttc", 3), (_WIN + "NirmalaB.ttf", 0), (_WIN + "Nirmala.ttc", 1)] + _noto("NotoSansDevanagari-Bold.ttf")),
    "telugu": (["Kohinoor Telugu", "Nirmala UI", "Noto Sans Telugu"],
               [(_MAC + "KohinoorTelugu.ttc", 3), (_WIN + "NirmalaB.ttf", 0), (_WIN + "Nirmala.ttc", 1)] + _noto("NotoSansTelugu-Bold.ttf")),
    "bengali": (["Kohinoor Bangla", "Nirmala UI", "Noto Sans Bengali"],
                [(_MAC + "KohinoorBangla.ttc", 3), (_WIN + "NirmalaB.ttf", 0), (_WIN + "Nirmala.ttc", 1)] + _noto("NotoSansBengali-Bold.ttf")),
    "gujarati": (["Kohinoor Gujarati", "Nirmala UI", "Noto Sans Gujarati"],
                 [(_MAC + "KohinoorGujarati.ttc", 0), (_WIN + "NirmalaB.ttf", 0), (_WIN + "Nirmala.ttc", 1)] + _noto("NotoSansGujarati-Bold.ttf")),
    "tamil": (["Tamil Sangam MN", "Nirmala UI", "Noto Sans Tamil"],
              [(_SUP + "Tamil Sangam MN.ttc", 2), (_WIN + "NirmalaB.ttf", 0), (_WIN + "Nirmala.ttc", 1)] + _noto("NotoSansTamil-Bold.ttf")),
    "kannada": (["Noto Sans Kannada", "Nirmala UI"],
                [(_MAC + "NotoSansKannada.ttc", 6), (_WIN + "NirmalaB.ttf", 0), (_WIN + "Nirmala.ttc", 1)] + _noto("NotoSansKannada-Bold.ttf")),
    "malayalam": (["Malayalam Sangam MN", "Nirmala UI", "Noto Sans Malayalam"],
                  [(_SUP + "Malayalam Sangam MN.ttc", 1), (_WIN + "NirmalaB.ttf", 0), (_WIN + "Nirmala.ttc", 1)] + _noto("NotoSansMalayalam-Bold.ttf")),
    "gurmukhi": (["Gurmukhi Sangam MN", "Nirmala UI", "Noto Sans Gurmukhi"],
                 [(_SUP + "Gurmukhi Sangam MN.ttc", 1), (_WIN + "NirmalaB.ttf", 0), (_WIN + "Nirmala.ttc", 1)] + _noto("NotoSansGurmukhi-Bold.ttf")),
    "oriya": (["Noto Sans Oriya", "Nirmala UI"],
              [(_MAC + "NotoSansOriya.ttc", 0), (_WIN + "NirmalaB.ttf", 0), (_WIN + "Nirmala.ttc", 1)] + _noto("NotoSansOriya-Bold.ttf")),
    "arabic": (["Geeza Pro", "Segoe UI", "Noto Sans Arabic"],
               [(_MAC + "GeezaPro.ttc", 1), (_WIN + "segoeuib.ttf", 0)] + _noto("NotoSansArabic-Bold.ttf")),
    "thai": (["Thonburi", "Leelawadee UI", "Noto Sans Thai"],
             [(_MAC + "Thonburi.ttc", 1), (_WIN + "LeelaUIb.ttf", 0)] + _noto("NotoSansThai-Bold.ttf")),
    "chinese": (["PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", "Noto Sans CJK SC"],
                [(_MAC + "PingFang.ttc", 0), (_MAC + "Hiragino Sans GB.ttc", 1), (_WIN + "msyhbd.ttc", 0),
                 ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", 0)]),
    "japanese": (["Hiragino Sans", "Yu Gothic", "Noto Sans CJK JP"],
                 [(_MAC + "ヒラギノ角ゴシック W6.ttc", 0), (_MAC + "Hiragino Sans GB.ttc", 1), (_WIN + "YuGothB.ttc", 0),
                  ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", 0)]),
    "korean": (["Apple SD Gothic Neo", "Malgun Gothic", "Noto Sans CJK KR"],
               [(_MAC + "AppleSDGothicNeo.ttc", 6), (_WIN + "malgunbd.ttf", 0),
                ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", 0)]),
}
# Scripts whose letters join or change shape next to each other: Pillow draws them wrongly unless
# it has raqm (few installs do); ffmpeg's libass always draws them right.
SHAPED = {"devanagari", "telugu", "bengali", "gujarati", "tamil", "kannada", "malayalam", "gurmukhi", "oriya",
          "arabic", "thai"}


# Indian letters look small at the size of English ones (their marks above and below take room).
BIGGER = {"devanagari", "telugu", "bengali", "gujarati", "tamil", "kannada", "malayalam", "gurmukhi", "oriya"}


def _sized(size: int, caps: list[Caption]) -> int:
    return round(size * 1.2) if script(caps) in BIGGER else size


def script(caps: list[Caption]) -> str:
    from .romanize import script_of
    return script_of(" ".join(c.text for c in caps))


def font_name(caps: list[Caption]) -> str:
    """The font libass is asked for. It finds a similar one when this exact font is missing."""
    names = SCRIPT_FONTS.get(script(caps), (["Arial"], []))[0]
    if os.name == "nt":
        return next((n for n in names if n in ("Nirmala UI", "Segoe UI", "Leelawadee UI", "Microsoft YaHei",
                                               "Yu Gothic", "Malgun Gothic")), names[0])
    if sys.platform == "darwin":
        return names[0]
    return next((n for n in names if n.startswith("Noto")), names[0])


def _shapes_text() -> bool:
    try:
        from PIL import features
        return bool(features.check("raqm"))
    except Exception:  # noqa: BLE001
        return False


def drawable(caps: list[Caption]) -> tuple[list[Caption] | None, str | None]:
    """The captions as they can be drawn here, and a note if they had to change. Without libass,
    Pillow can't join Indian or Arabic letters (unless it has raqm): Indian scripts are then
    written in English letters instead; others have no captions."""
    sc = script(caps)
    if sc not in SHAPED or how_drawn() != "pictures" or _shapes_text():
        return caps, None
    from .romanize import can_romanize, romanize
    name = sc.capitalize() if sc != "devanagari" else "Hindi"
    if not can_romanize(sc):
        return None, (f"No captions: this ffmpeg can't draw {name} letters (no libass). "
                      "O3in's own ffmpeg can.")
    for c in caps:
        for w in c.words:
            w.text = romanize(w.text)
    return caps, (f"Captions are in English letters: this ffmpeg can't draw {name} letters (no libass). "
                  "O3in's own ffmpeg can.")


def ass(caps: list[Caption], width: int, height: int) -> str:
    """Captions drawn for a picture of this size: big, bold, white with a dark edge, low in the
    middle (above where the apps put their buttons on tall videos), the spoken word in yellow."""
    size, margin, side = caption_layout(width, height)
    size = _sized(size, caps)
    head = ("[Script Info]\nScriptType: v4.00+\nWrapStyle: 0\nScaledBorderAndShadow: yes\n"
            f"PlayResX: {width}\nPlayResY: {height}\n\n"
            "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
            "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
            "Alignment, MarginL, MarginR, MarginV, Encoding\n"
            f"Style: Cap,{font_name(caps)},{size},&H00FFFFFF,&H00FFFFFF,&H00101010,&H80000000,-1,0,0,0,100,100,0,0,1,"
            f"{max(2, round(size * 0.12))},{max(1, round(size * 0.05))},2,{side},{side},{margin},1\n\n"
            "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
    lines = []
    for c in caps:
        # One line per spoken word: the caption with that word lit, from when it is said until
        # the next word (or the caption's end). The first one pops in.
        for i, w in enumerate(c.words):
            start = c.start if i == 0 else w.start
            end = c.words[i + 1].start if i + 1 < len(c.words) else c.end
            if end <= start:
                continue
            parts = []
            for j, other in enumerate(c.words):
                t = _ass_text(other.text)
                parts.append("{\\c&H00E5FF&}" + t + "{\\c&HFFFFFF&}" if j == i else t)
            pop = "{\\fscx92\\fscy92\\t(0,90,\\fscx100\\fscy100)}" if i == 0 else ""
            lines.append(f"Dialogue: 0,{_ass_clock(start)},{_ass_clock(end)},Cap,,0,0,0,,{pop}{' '.join(parts)}")
    return head + "\n".join(lines) + "\n"


def srt_name(src: Path) -> Path:
    out = src.with_suffix(".srt")
    n = 2
    while out.exists():
        out = src.with_name(f"{src.stem} {n}.srt")
        n += 1
    return out


# ----------------------------------------------------------------- drawn as pictures (no libass)

# Bold fonts most systems have, best first. Pillow's own font is used if none is found.
FONTS = [
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf", "/Library/Fonts/Arial Bold.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
    "C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/segoeuib.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/noto/NotoSans-Bold.ttf", "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
]
WHITE, LIT, EDGE = (255, 255, 255, 255), (255, 229, 0, 255), (16, 16, 16, 255)


def _font(size: int, script_name: str = "latin"):
    from PIL import ImageFont
    files = SCRIPT_FONTS.get(script_name, ([], []))[1] + [(f, 1 if f.endswith(".ttc") else 0) for f in FONTS]
    for f, index in files:  # Helvetica Bold is index 1 of Helvetica.ttc
        if os.path.isfile(f):
            try:
                return ImageFont.truetype(f, size, index=index)
            except OSError:
                continue
    try:
        return ImageFont.load_default(size)
    except TypeError:  # Pillow before 10.1
        return ImageFont.load_default()


def _picture(words: list[str], lit: int, width: int, height: int, font, size: int, below: int, side: int):
    """One caption, the word `lit` in yellow, on a transparent picture the size of the video."""
    from PIL import Image, ImageDraw
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    space = d.textlength(" ", font=font)
    widths = [d.textlength(w, font=font) for w in words]
    lines, cur, room = [], [], width - 2 * side
    for i, w in enumerate(widths):  # wrap within the room, word by word
        if cur and sum(widths[j] for j in cur) + space * len(cur) + w > room:
            lines.append(cur)
            cur = []
        cur.append(i)
    lines.append(cur)
    edge, step = max(2, round(size * 0.12)), round(size * 1.18)
    shadow = max(1, round(size * 0.05))
    base = height - below - step * (len(lines) - 1)
    for n, line in enumerate(lines):
        x = (width - (sum(widths[j] for j in line) + space * (len(line) - 1))) / 2
        y = base + n * step
        for j in line:
            d.text((x + shadow, y + shadow), words[j], font=font, fill=(0, 0, 0, 128), anchor="ls",
                   stroke_width=edge, stroke_fill=(0, 0, 0, 128))
            d.text((x, y), words[j], font=font, fill=LIT if j == lit else WHITE, anchor="ls",
                   stroke_width=edge, stroke_fill=EDGE)
            x += widths[j] + space
    return img


def pictures(caps: list[Caption], width: int, height: int, folder: Path) -> str:
    """Draw every caption state as a picture in `folder` and write the list that times them (an
    ffmpeg "concat" list). Returns the list's file name, relative to `folder`."""
    from PIL import Image
    size, below, side = caption_layout(width, height)
    size = _sized(size, caps)
    font = _font(size, script(caps))
    Image.new("RGBA", (width, height), (0, 0, 0, 0)).save(folder / "none.png")
    entries, t, n = [], 0.0, 0
    for c in caps:
        words = [w.text for w in c.words]
        for i, w in enumerate(c.words):
            start = c.start if i == 0 else w.start
            end = c.words[i + 1].start if i + 1 < len(c.words) else c.end
            if end - start < 0.01:
                continue
            if start - t >= 0.01:
                entries.append(("none.png", start - t))
            n += 1
            name = f"cap{n:05d}.png"
            _picture(words, i, width, height, font, size, below, side).save(folder / name, optimize=False, compress_level=1)
            entries.append((name, end - max(start, t)))
            t = end
    entries.append(("none.png", 1.0))
    lines = ["ffconcat version 1.0"] + [f"file '{f}'\nduration {d:.3f}" for f, d in entries] + ["file 'none.png'"]
    (folder / "captions.ffconcat").write_text("\n".join(lines) + "\n", "utf-8")
    return "captions.ffconcat"


__all__ = ["MODEL", "CaptionError", "Caption", "Word", "missing", "can_draw", "model_ready", "ensure_model",
           "listen", "group", "srt", "ass", "drawable", "font_name", "LANGUAGES", "LETTERS", "TURBO", "srt_name", "libass", "pillow", "how_drawn", "pictures", "caption_layout"]
