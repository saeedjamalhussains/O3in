"""Quality selection with a strict zero-downgrade policy.

Everything here is pure logic over normalised format descriptions, so it is
independent of any particular extractor and fully unit-testable.

Rules:
* Only formats that genuinely exist at the source are ever offered.
* "original" picks the best accessible representation (resolution, then
  dynamic range, then frame rate, then bitrate).
* Constraints the user sets are never silently relaxed: if nothing matches,
  QualityUnavailable is raised with what *is* available.
* Lower qualities are chosen from smaller source representations, never by
  re-encoding.
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from enum import Enum


class Mode(str, Enum):
    ORIGINAL = "original"
    CUSTOM = "custom"
    BALANCED = "balanced"
    DATA_SAVER = "data_saver"
    VIDEO_ONLY = "video_only"
    AUDIO_ONLY = "audio_only"
    IMAGES_ONLY = "images_only"
    COMPLETE_POST = "complete_post"


DYNAMIC_RANGE_RANK = {"SDR": 0, "HLG": 1, "HDR10": 2, "HDR": 2, "HDR10+": 3, "DV": 4}
STANDARD_HEIGHTS = (144, 240, 360, 480, 720, 1080, 1440, 2160, 4320)
# The heights resolutions are known by. Films are often wider than 16:9 (3840x1608, 1920x800),
# so their short side alone would read as "1608p"; they are named by their width's class instead.
STANDARD_HEIGHTS = (144, 240, 360, 480, 720, 1080, 1440, 2160, 4320)
RESOLUTION_LABELS = {1080: "1080p Full HD", 1440: "1440p QHD", 2160: "2160p 4K UHD", 4320: "4320p 8K UHD"}


class QualityUnavailable(Exception):
    def __init__(self, message: str, available: list[str] | None = None):
        super().__init__(message)
        self.available = available or []


class ContainerIncompatible(Exception):
    def __init__(self, message: str, compatible: list[str]):
        super().__init__(message)
        self.compatible = compatible


def codec_family(codec: str | None) -> str | None:
    if not codec or codec == "none":
        return None
    c = codec.lower()
    for prefix, fam in (
        ("avc", "h264"), ("h264", "h264"),
        ("hev", "hevc"), ("hvc", "hevc"), ("h265", "hevc"), ("dvh", "hevc"), ("dvhe", "hevc"),
        ("av01", "av1"), ("av1", "av1"), ("dav1", "av1"),
        ("vp09", "vp9"), ("vp9", "vp9"), ("vp8", "vp8"),
        ("mp4a", "aac"), ("aac", "aac"), ("opus", "opus"), ("vorbis", "vorbis"),
        ("flac", "flac"), ("alac", "alac"), ("mp3", "mp3"), ("ec-3", "eac3"), ("eac3", "eac3"), ("ac-3", "ac3"), ("ac3", "ac3"),
    ):
        if c.startswith(prefix):
            return fam
    return c.split(".")[0]


@dataclass
class MediaFormat:
    id: str
    ext: str | None = None
    width: int | None = None
    height: int | None = None
    fps: float | None = None
    vcodec: str | None = None
    acodec: str | None = None
    dynamic_range: str = "SDR"
    tbr: float | None = None  # total kbit/s
    abr: float | None = None  # audio kbit/s
    asr: int | None = None
    audio_channels: int | None = None
    filesize: int | None = None
    note: str | None = None

    @property
    def has_video(self) -> bool:
        return codec_family(self.vcodec) is not None

    @property
    def has_audio(self) -> bool:
        return codec_family(self.acodec) is not None

    @property
    def is_muxed(self) -> bool:
        return self.has_video and self.has_audio

    @property
    def short_side(self) -> int | None:
        if self.width and self.height:
            return min(self.width, self.height)  # portrait shorts report 1080x1920
        return self.height

    @property
    def resolution(self) -> int | None:
        """The resolution people know this video by: 3840x2026 is 2160p (4K), not 2026p."""
        short = self.short_side
        if not (self.width and self.height and short):
            return short
        long = max(self.width, self.height)
        for std in reversed(STANDARD_HEIGHTS):
            if std > short and long >= round(std * 16 / 9) * 0.97:
                return std
        return short

    def video_key(self):
        return (
            self.resolution or 0,
            DYNAMIC_RANGE_RANK.get((self.dynamic_range or "SDR").upper(), 0),
            self.fps or 0,
            self.tbr or 0,
        )

    @property
    def is_processed_audio(self) -> bool:
        """Dynamic-range-compressed variants (e.g. YouTube '-drc') are altered audio."""
        return self.id.lower().endswith("-drc") or "drc" in (self.note or "").lower()

    def audio_key(self):
        lossless = codec_family(self.acodec) in ("flac", "alac")
        return (not self.is_processed_audio, lossless, self.abr or self.tbr or 0,
                self.audio_channels or 0, self.asr or 0)

    def label(self) -> str:
        if self.has_video:
            h = self.resolution or 0
            res = RESOLUTION_LABELS.get(h, f"{h}p")
            fps = f"{self.fps:g}fps" if self.fps else ""
            parts = [res, fps, self.dynamic_range or "SDR", codec_family(self.vcodec) or ""]
            if self.is_muxed:
                parts.append("+ " + (codec_family(self.acodec) or ""))
            return " ".join(p for p in parts if p)
        if self.has_audio:
            br = f"{self.abr:.0f}kbps" if self.abr else ""
            return " ".join(p for p in ["audio", codec_family(self.acodec) or "", br] if p)
        return self.id

    def to_dict(self) -> dict:
        d = asdict(self)
        d["label"] = self.label()
        d["resolution"] = self.resolution
        return d


@dataclass
class Preferences:
    mode: Mode = Mode.ORIGINAL
    max_height: int | None = None
    exact_height: int | None = None
    dynamic_range: str | None = None  # "SDR", "HDR10", "DV", ... or None = best
    min_fps: float | None = None
    exact_fps: float | None = None
    vcodec: str | None = None  # family: h264/hevc/vp9/av1
    acodec: str | None = None
    container: str | None = None  # mp4/webm/mkv or None = auto
    max_filesize: int | None = None  # bytes
    items: list[int] | None = None  # which items of a multi-item post to save (0-based); None = all

    def wants(self, index: int) -> bool:
        return self.items is None or index in self.items

    @classmethod
    def from_dict(cls, d: dict) -> "Preferences":
        d = dict(d or {})
        if "mode" in d and d["mode"]:
            d["mode"] = Mode(d["mode"])
        if d.get("items") is not None:
            d["items"] = parse_items(d["items"])
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in d.items() if k in known and v not in ("", None)})


def parse_items(value) -> list[int]:
    """Item choice from the app (a list of 0-based indexes) or the command line ("1,3,5-7",
    counted from 1). Returns sorted 0-based indexes; raises ValueError when nothing is chosen."""
    out: set[int] = set()
    if isinstance(value, str):
        for part in filter(None, (p.strip() for p in value.split(","))):
            a, _, b = part.partition("-")
            if not a.isdigit() or (b and not b.isdigit()) or int(a) < 1 or (b and int(b) < int(a)):
                raise ValueError(f"Not an item number or range: {part!r}. Use numbers like 1,3,5-7.")
            out.update(range(int(a) - 1, int(b or a)))
    elif isinstance(value, (list, tuple)):
        for v in value:
            if isinstance(v, bool) or not isinstance(v, int) or v < 0:
                raise ValueError("Item numbers must be whole numbers.")
            out.add(v)
    else:
        raise ValueError("Item numbers must be a list.")
    if not out:
        raise ValueError("Choose at least one item.")
    return sorted(out)


@dataclass
class Selection:
    video: MediaFormat | None
    audio: MediaFormat | None
    container: str | None
    notes: list[str] = field(default_factory=list)
    video_only: bool = False  # sound left out on purpose

    @property
    def format_spec(self) -> str:
        ids = [f.id for f in (self.video, self.audio) if f is not None]
        return "+".join(ids)

    @property
    def needs_merge(self) -> bool:
        return self.video is not None and self.audio is not None

    def to_dict(self) -> dict:
        return {
            "video": self.video.to_dict() if self.video else None,
            "audio": self.audio.to_dict() if self.audio else None,
            "container": self.container,
            "format_spec": self.format_spec,
            "needs_merge": self.needs_merge,
            "notes": self.notes,
        }


# ---------------------------------------------------------------- containers

_CONTAINER_SUPPORT = {
    "mp4": ({"h264", "hevc", "av1", "vp9"}, {"aac", "opus", "flac", "alac", "mp3", "ac3", "eac3"}),
    "webm": ({"vp8", "vp9", "av1"}, {"opus", "vorbis"}),
    "mkv": (None, None),  # Matroska holds anything we can stream-copy
}
_AUDIO_CONTAINER = {"aac": "m4a", "alac": "m4a", "opus": "opus", "vorbis": "ogg", "flac": "flac", "mp3": "mp3"}

# The Android app saves every download as one MP4, joined by Android's own muxer (no ffmpeg on
# phones): H.264 or HEVC video with AAC sound, all copied as they are.
ANDROID_CONTAINERS = {"mp4": ({"h264", "hevc"}, {"aac"})}
_MUX_LIMITED = False


def limit_containers(table: dict) -> None:
    """Only make these containers (the Android app). Video and sound are chosen among the
    codecs they hold, so the result is always one file; other codecs are used only when the
    source offers nothing else."""
    global _CONTAINER_SUPPORT, _MUX_LIMITED
    _CONTAINER_SUPPORT = dict(table)
    _MUX_LIMITED = True


def joinable(f: MediaFormat) -> bool:
    """Whether this video fits one of the allowed containers (always true without limits)."""
    if not _MUX_LIMITED:
        return True
    if f.is_muxed and f.ext in _CONTAINER_SUPPORT and codec_family(f.vcodec) == "unknown":
        return True  # already a finished file of an allowed kind: it is saved as it is
    vf, af = codec_family(f.vcodec), codec_family(f.acodec) if f.is_muxed else None
    return any((vs is None or vf in vs) and (af is None or as_ is None or af in as_)
               for vs, as_ in _CONTAINER_SUPPORT.values())


def _audio_fits(f: MediaFormat) -> bool:
    af = codec_family(f.acodec)
    return any(as_ is None or af in as_ for _, as_ in _CONTAINER_SUPPORT.values())


def compatible_containers(video: MediaFormat | None, audio: MediaFormat | None) -> list[str]:
    vf = codec_family(video.vcodec) if video else None
    af = codec_family((audio or video).acodec) if (audio or video) else None
    if video is None and audio is not None:
        native = _AUDIO_CONTAINER.get(af or "")
        return ([native] if native else []) + ["mka"]
    if audio is None and vf == "unknown" and video.ext in _CONTAINER_SUPPORT:
        return [video.ext]  # a finished file the site doesn't describe: it stays as it comes
    out = []
    for name, (vs, as_) in _CONTAINER_SUPPORT.items():
        if vs is not None and vf not in vs:
            continue
        if as_ is not None and af is not None and af not in as_:
            continue
        out.append(name)
    return out


def choose_container(video, audio, requested: str | None) -> str:
    options = compatible_containers(video, audio)
    if requested:
        if requested in options:
            return requested
        raise ContainerIncompatible(
            f"{requested} cannot hold these streams without re-encoding", options
        )
    vf = codec_family(video.vcodec) if video else None
    af = codec_family((audio or video).acodec) if (audio or video) else None
    if video is None:
        return options[0]
    if audio is None and vf == "unknown" and video.ext in _CONTAINER_SUPPORT:
        return video.ext  # a finished file the site doesn't describe: keep it as it comes
    if _MUX_LIMITED and "mkv" not in _CONTAINER_SUPPORT:
        return options[0] if options else "mkv"  # no container fits: the streams stay separate
    # Prefer the most widely playable container that keeps everything lossless.
    if vf in ("h264", "hevc") and af in (None, "aac", "alac", "ac3", "eac3", "mp3"):
        return "mp4"
    if vf in ("vp9", "av1", "vp8") and af in (None, "opus", "vorbis") and "webm" in options:
        return "webm"
    if (video.dynamic_range or "SDR").upper() == "DV" and "mp4" in options:
        return "mp4"  # Dolby Vision signalling survives best in MP4
    return "mkv"


# ----------------------------------------------------------------- selection

def _available(formats: list[MediaFormat]) -> list[str]:
    seen = []
    for f in sorted(formats, key=lambda f: f.video_key() if f.has_video else (0,), reverse=True):
        lbl = f.label()
        if lbl not in seen:
            seen.append(lbl)
    return seen


def _filter_video(videos: list[MediaFormat], p: Preferences) -> list[MediaFormat]:
    out = videos
    if p.exact_height:
        out = [f for f in out if f.resolution == p.exact_height]
    if p.max_height:
        out = [f for f in out if (f.resolution or 0) <= p.max_height]
    if p.dynamic_range:
        want = p.dynamic_range.upper()
        out = [f for f in out if (f.dynamic_range or "SDR").upper() == want]
    if p.min_fps:
        out = [f for f in out if (f.fps or 0) >= p.min_fps]
    if p.exact_fps:
        out = [f for f in out if f.fps and round(f.fps) == round(p.exact_fps)]
    if p.vcodec:
        out = [f for f in out if codec_family(f.vcodec) == p.vcodec.lower()]
    return out


def _estimated_size(v: MediaFormat | None, a: MediaFormat | None) -> int | None:
    sizes = [f.filesize for f in (v, a) if f is not None]
    if any(s is None for s in sizes):
        return None
    return sum(sizes)  # type: ignore[arg-type]


SILENT = "This video has no sound: the site only offers it without any."
_NATIVE_AUDIO = {"vp9": "opus", "av1": "opus", "vp8": "opus", "h264": "aac", "hevc": "aac"}


def pair_audio(video: MediaFormat, pool: list[MediaFormat], best: MediaFormat | None) -> MediaFormat | None:
    """Among audio tracks equal in quality to the best (same class, bitrate within
    5%), prefer the codec that shares a native container with the video, so the
    merge needs no fallback to MKV. Never trades away audio quality."""
    if best is None:
        return None
    want = _NATIVE_AUDIO.get(codec_family(video.vcodec) or "")
    b_key = best.audio_key()
    b_rate = b_key[2] or 0
    for a in sorted(pool, key=MediaFormat.audio_key, reverse=True):
        k = a.audio_key()
        if k[:2] != b_key[:2] or (b_rate and (k[2] or 0) < b_rate * 0.95):
            continue
        if codec_family(a.acodec) == want:
            return a
    return best


def select(formats: list[MediaFormat], prefs: Preferences | None = None) -> Selection:
    p = prefs or Preferences()
    videos = [f for f in formats if f.has_video]
    audios = [f for f in formats if f.has_audio and not f.has_video]
    muxed_audio = [f for f in formats if f.is_muxed]
    notes: list[str] = []

    if p.mode == Mode.IMAGES_ONLY:
        return Selection(None, None, None, ["Images only: no video or audio streams selected."])

    # ---- audio
    audio_pool = audios or muxed_audio
    if _MUX_LIMITED:
        audio_pool = [f for f in audio_pool if _audio_fits(f)] or audio_pool
    if p.acodec:
        audio_pool = [f for f in audio_pool if codec_family(f.acodec) == p.acodec.lower()]
        if not audio_pool:
            raise QualityUnavailable(f"No {p.acodec} audio is available from the source.",
                                     _available([f for f in formats if f.has_audio]))
    best_audio = max(audio_pool, key=MediaFormat.audio_key) if audio_pool else None

    if p.mode == Mode.AUDIO_ONLY:
        if best_audio is None:
            raise QualityUnavailable("This post has no audio track.")
        if best_audio.has_video:
            if not any(f.abr for f in audio_pool):
                # Audio quality isn't reported for combined files, and their total bitrate is mostly
                # video. Don't fetch a huge video just for its sound: use the smallest one whose
                # audio codec is known.
                known = [f for f in audio_pool if codec_family(f.acodec) != "unknown"] or audio_pool
                best_audio = min(known, key=lambda f: (f.filesize or float("inf"), f.tbr or float("inf")))
                notes.append("The source doesn't say which file has the best audio, so O3in takes it "
                             "from the smallest combined file. The audio is copied out unchanged.")
            else:
                notes.append("The sound is only inside combined files, so O3in copies it out unchanged.")
        return Selection(None, best_audio, choose_container(None, best_audio, p.container), notes)

    # ---- video
    if not videos:
        if best_audio is not None:
            return Selection(None, best_audio, choose_container(None, best_audio, p.container),
                             ["No video stream available; saving the audio track."])
        raise QualityUnavailable("No downloadable video or audio was found.")

    if p.mode == Mode.BALANCED and not p.max_height:
        p = Preferences(**{**p.__dict__, "max_height": 1080})
        notes.append("Balanced: the best version up to 1080p.")
    candidates = _filter_video(videos, p)
    if not candidates:
        raise QualityUnavailable(
            "The requested quality is not offered by the source. Nothing was downgraded.",
            _available(videos),
        )
    if not audios and p.mode != Mode.VIDEO_ONLY and any(f.is_muxed for f in candidates):
        # No separate audio exists, so a silent video would need a second, whole video file
        # just for its sound. Choose among the videos that already carry audio.
        candidates = [f for f in candidates if f.is_muxed]

    if _MUX_LIMITED:
        # Only videos that end up as an allowed file *with their sound*: a silent video is worse
        # than a lower resolution.
        sound = p.mode == Mode.VIDEO_ONLY or any(_audio_fits(a) for a in audios)
        fits = [f for f in candidates if joinable(f)]
        candidates = ([f for f in fits if f.is_muxed or sound]
                      or [f for f in candidates if f.is_muxed] or fits or candidates)

    if p.mode == Mode.DATA_SAVER:
        # Smallest representation that is still >= 360p if any exist; no re-encoding.
        floor = [f for f in candidates if (f.resolution or 0) >= 360] or candidates
        video = min(floor, key=lambda f: (f.filesize or float("inf"), f.tbr or float("inf"), f.resolution or 0))
        notes.append("Data saver: the smallest version at 360p or better.")
    else:
        # Sites list formats worst first, so among equals the later one is the better one.
        video = max(reversed(candidates), key=MediaFormat.video_key)

    audio = None
    if p.mode != Mode.VIDEO_ONLY and not video.has_audio:
        audio = pair_audio(video, audio_pool, best_audio) if not p.acodec else best_audio
        if audio is None:
            notes.append(SILENT)
    if p.mode == Mode.VIDEO_ONLY and video.has_audio:
        notes.append("At this quality the sound is only in a combined file, so O3in keeps it as it is.")

    if p.max_filesize:
        size = _estimated_size(video, audio)
        if size is not None and size > p.max_filesize:
            fitting = [f for f in candidates if (_estimated_size(f, audio) or 0) <= p.max_filesize and f.filesize]
            if not fitting:
                raise QualityUnavailable("No version of this video fits the file size limit.", _available(candidates))
            video = max(fitting, key=MediaFormat.video_key)
            notes.append("O3in picked the best version within the file size limit.")

    container = choose_container(video, audio, p.container)
    if (video.dynamic_range or "SDR").upper() != "SDR":
        notes.append(f"{video.dynamic_range} is kept, because nothing is re-encoded.")
    return Selection(video, audio, container, notes, video_only=p.mode == Mode.VIDEO_ONLY)


def _positive(v):
    """Sources sometimes report -1 or negative sizes for 'unknown'."""
    return v if isinstance(v, (int, float)) and v > 0 else None


def from_ytdlp(fmt: dict) -> MediaFormat:
    """Normalise a yt-dlp format dict. yt-dlp uses None for 'unknown' and the
    string 'none' for 'absent'; unknown codecs are kept as 'unknown'."""
    vcodec, acodec = fmt.get("vcodec"), fmt.get("acodec")
    if vcodec is None and (fmt.get("height") or fmt.get("width")):
        vcodec = "unknown"
    if vcodec is None and acodec is None and fmt.get("ext") in ("mp4", "webm", "mov") \
            and fmt.get("protocol", "https") in ("http", "https"):
        # A plain video file the site describes no further (Facebook's "sd" and "hd"): it holds
        # picture and sound.
        vcodec = acodec = "unknown"
    if acodec is None and vcodec not in (None, "none"):
        acodec = "unknown" if fmt.get("ext") in ("mp4", "webm", "mov", "flv") else "none"
    return MediaFormat(
        id=str(fmt.get("format_id")),
        ext=fmt.get("ext"),
        width=fmt.get("width"),
        height=fmt.get("height"),
        fps=fmt.get("fps"),
        vcodec=vcodec,
        acodec=acodec,
        dynamic_range=(fmt.get("dynamic_range") or "SDR"),
        tbr=_positive(fmt.get("tbr")),
        abr=_positive(fmt.get("abr")),
        asr=fmt.get("asr"),
        audio_channels=fmt.get("audio_channels"),
        filesize=_positive(fmt.get("filesize")) or _positive(fmt.get("filesize_approx")),
        note=fmt.get("format_note"),
    )
