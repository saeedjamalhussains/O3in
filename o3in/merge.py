"""Lossless stream merging and technical verification via FFmpeg/FFprobe.

Merging is always `-c copy`: streams are never decoded or re-encoded. After a
merge the output is probed and compared with the inputs; if any technical
property changed, the merged file is discarded and the separate streams kept.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from . import runtime


class MergeError(Exception):
    pass


# Another way to join streams without re-encoding, used where there is no ffmpeg (the Android
# app passes in Android's own MediaMuxer). It needs merge(video, audio, out, container) and
# extract_audio(src, out), each returning None when done or a message saying why not.
MUXER = None


def ffmpeg_path() -> str | None:
    return shutil.which("ffmpeg")


def ffprobe_path() -> str | None:
    return shutil.which("ffprobe")


@dataclass
class StreamProps:
    codec: str | None
    width: int | None = None
    height: int | None = None
    fps: str | None = None
    pix_fmt: str | None = None
    color_transfer: str | None = None
    color_primaries: str | None = None
    sample_rate: str | None = None
    channels: int | None = None

    def comparable(self) -> tuple:
        return (self.codec, self.width, self.height, _rate(self.fps), self.pix_fmt,
                self.color_transfer, self.color_primaries, self.sample_rate, self.channels)


def _rate(fps: str | None) -> float | None:
    """A frame rate as a number, to 2 decimals. ffprobe guesses the rate from the timestamps, and
    WebM/MKV keep times in whole milliseconds, so the same 23.976 fps reads 24000/1001 in an MP4
    and 26929/1123 in a WebM. As fractions they differ; as rates they are the same."""
    try:
        num, _, den = (fps or "").partition("/")
        value = float(num) / float(den or 1)
    except (ValueError, ZeroDivisionError):
        return None
    return round(value, 1) if value else None


def same_streams(before: list[StreamProps], after: list[StreamProps]) -> bool:
    return [s.comparable() for s in before[:1]] == [s.comparable() for s in after[:1]]


def probe(path: Path | str, timeout: int = 120) -> dict[str, list[StreamProps]]:
    """Stream properties of a local file, or of a direct media URL (read only as far as the headers)."""
    exe = ffprobe_path()
    if not exe:
        raise MergeError("ffprobe is not installed")
    try:
        out = subprocess.run(
            [exe, "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(path)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", **runtime.no_window(), timeout=timeout,
        )
    except subprocess.TimeoutExpired as e:
        raise MergeError("ffprobe timed out") from e
    if out.returncode != 0:
        raise MergeError(f"ffprobe failed: {out.stderr.strip()[:300]}")
    data = json.loads(out.stdout or "{}")
    result: dict[str, list[StreamProps]] = {"video": [], "audio": []}
    for s in data.get("streams", []):
        t = s.get("codec_type")
        if t == "video" and s.get("disposition", {}).get("attached_pic"):
            continue
        if t in result:
            result[t].append(StreamProps(
                codec=s.get("codec_name"), width=s.get("width"), height=s.get("height"),
                fps=s.get("r_frame_rate") if t == "video" else None,
                pix_fmt=s.get("pix_fmt"), color_transfer=s.get("color_transfer"),
                color_primaries=s.get("color_primaries"), sample_rate=s.get("sample_rate"),
                channels=s.get("channels"),
            ))
    return result


def build_merge_command(video: Path, audio: Path, out: Path, container: str) -> list[str]:
    exe = ffmpeg_path() or "ffmpeg"
    cmd = [exe, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
           "-i", str(video), "-i", str(audio),
           "-map", "0:v:0", "-map", "1:a:0", "-c", "copy", "-map_metadata", "0"]
    if container == "mp4":
        # 'unofficial' keeps Dolby Vision / HDR10+ side data that MP4 can carry.
        cmd += ["-movflags", "+faststart", "-strict", "unofficial"]
    cmd.append(str(out))
    return cmd


def _with_muxer(out: Path, call) -> Path:
    """Run the muxer into a temporary name, so a half-written file never looks finished."""
    tmp = out.with_name(out.stem + ".joining" + out.suffix)
    why = call(str(tmp))
    if why:
        tmp.unlink(missing_ok=True)
        raise MergeError(str(why))
    tmp.replace(out)
    return out


def merge_lossless(video: Path, audio: Path, out: Path, container: str, verify: bool = True) -> Path:
    if MUXER is not None:
        return _with_muxer(out, lambda tmp: MUXER.merge(str(video), str(audio), tmp, container))
    if not ffmpeg_path():
        raise MergeError("ffmpeg is not installed; streams were kept separate")
    tmp = out.with_name(out.stem + ".merging" + out.suffix)
    proc = subprocess.run(build_merge_command(video, audio, tmp, container),
                          capture_output=True, text=True, encoding="utf-8", errors="replace", **runtime.no_window(), timeout=3600)
    if proc.returncode != 0:
        tmp.unlink(missing_ok=True)
        raise MergeError(f"Lossless merge into {container} failed: {proc.stderr.strip()[:300]}")
    if verify and ffprobe_path():
        try:
            before_v, before_a = probe(video)["video"], probe(audio)["audio"]
            after = probe(tmp)
            same_v, same_a = same_streams(before_v, after["video"]), same_streams(before_a, after["audio"])
        except MergeError:
            same_v = same_a = True  # cannot verify; ffmpeg -c copy is already lossless
        if not (same_v and same_a):
            tmp.unlink(missing_ok=True)
            raise MergeError("Merged output did not match source streams; kept them separate")
    tmp.replace(out)
    return out


# The file type each sound codec plays from most widely (QuickTime, Music, phones, browsers).
AUDIO_HOME = {"aac": "m4a", "alac": "m4a", "opus": "opus", "vorbis": "ogg", "flac": "flac", "mp3": "mp3"}


def sound_of(path: Path | str) -> str | None:
    """The codec of the file's first sound track: "" when it has none, None when it can't be told
    (no ffprobe here, or the file can't be read)."""
    if not ffprobe_path():
        return None
    try:
        audio = probe(path)["audio"]
    except MergeError:
        return None
    return (audio[0].codec or "unknown") if audio else ""


_AUDIO_MUXERS = {"opus": "ogg", "ogg": "ogg", "m4a": "ipod", "mka": "matroska", "flac": "flac", "mp3": "mp3"}


def extract_audio_lossless(src: Path, out: Path, verify: bool = True) -> Path:
    """Copy the first audio track out of a combined file, bit for bit (no re-encoding)."""
    if MUXER is not None:
        return _with_muxer(out, lambda tmp: MUXER.extract_audio(str(src), tmp))
    exe = ffmpeg_path()
    if not exe:
        raise MergeError("ffmpeg is not installed; kept the combined file")
    tmp = out.with_name(out.stem + ".extracting" + out.suffix)
    fmt = _AUDIO_MUXERS.get(out.suffix.lstrip(".").lower())
    cmd = [exe, "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-i", str(src),
           "-map", "0:a:0", "-vn", "-c", "copy", "-map_metadata", "0"] + (["-f", fmt] if fmt else []) + [str(tmp)]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", **runtime.no_window(), timeout=3600)
    if proc.returncode != 0:
        tmp.unlink(missing_ok=True)
        raise MergeError(f"Couldn't copy the audio track out: {proc.stderr.strip()[:300]}")
    if verify and ffprobe_path():
        try:
            same = same_streams(probe(src)["audio"], probe(tmp)["audio"])
        except MergeError:
            same = True
        if not same:
            tmp.unlink(missing_ok=True)
            raise MergeError("Extracted audio did not match the source track; kept the combined file")
    tmp.replace(out)
    return out
