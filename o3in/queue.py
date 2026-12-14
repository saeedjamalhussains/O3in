"""Download queue: concurrency, retries with backoff, pause/resume, cancel. A download can be
followed by auto framing (vertical, square… versions), and a video file can be framed on its own."""

from __future__ import annotations

import itertools
import shutil
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from . import access

# Auto framing and captions are desktop-only: the Android app leaves reframe.py and captions.py
# out, so they are loaded only when a job asks for framing.


def _framing():
    from . import reframe
    return reframe
from .engine import Engine, EngineError
from .quality import Preferences

TERMINAL = {"done", "failed", "cancelled"}
# O3in keeps no download history: a saved or cancelled download leaves the queue this many
# seconds after it ends (time to see "Saved" and open its folder). Failed ones stay, to show why.
FORGET_AFTER = 10
# Framing uses every processor core: one video at a time keeps the computer usable.
_FRAMING = threading.Semaphore(1)


@dataclass
class Job:
    id: int
    url: str
    prefs: Preferences
    status: str = "queued"  # queued|analysing|downloading|framing|done|failed|cancelled
    title: str | None = None
    platform: str | None = None
    downloaded: int = 0
    total: int | None = None
    speed: float | None = None
    eta: float | None = None
    attempts: int = 0
    error: str | None = None
    reason: str | None = None
    files: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    thumbnail: str | None = None
    folder: str | None = None  # where this download goes, fixed when it was added
    frames: list[str] = field(default_factory=list)  # shapes to make after saving, e.g. ["9:16"]
    frame_opts: dict = field(default_factory=dict)  # how: fit, sound, captions (see reframe.options)
    stage: str | None = None  # what framing is doing right now, e.g. "Listening for captions"
    source: str | None = None  # a video file on this computer to frame (no download)
    only_framed: bool = False  # keep only the framed versions, not the downloaded original
    _post: object = field(default=None, repr=False)
    # Progress over the whole download: a video and its sound, or every item of a carousel, are
    # separate files. Without this the bar would start again at 0% for each one.
    expected: int | None = None  # bytes of everything chosen, when the site says
    finished: int = 0  # bytes of the files already done
    shown: float | None = None  # the percent of this step last shown; it never goes back
    # A download that is then framed is one bar: the download fills its first part, the framing
    # the rest, so the bar never starts again from 0. (start, end) of the current step, 0–100.
    span: tuple[float, float] = (0.0, 100.0)
    overall: float | None = None  # the percent of the whole job last shown; it never goes back
    ended: float | None = None  # when it was saved or cancelled (time.monotonic)

    def progress(self, d: dict) -> None:
        status = d.get("status")
        if status == "planned":
            self.expected = d.get("expected_bytes") or None
            return
        if status == "finished":
            self.finished += self.total or self.downloaded
            self.downloaded, self.total = 0, None
        else:
            if d.get("downloaded_bytes") is not None:
                self.downloaded = d["downloaded_bytes"]
            self.total = d.get("total_bytes") or d.get("total_bytes_estimate") or self.total
        self.speed = d.get("speed") if status != "finished" else self.speed
        if not self.expected and self.finished:
            # Several files of unknown total size: a percent would only be for this one file and
            # would start again at 0 for the next, so show that it is working instead.
            self.shown = self.eta = None
            return
        whole = max(self.expected or 0, self.finished + (self.total or 0))
        if not whole:
            return
        left = max(0, whole - self.finished - self.downloaded)
        self.eta = left / self.speed if self.speed else d.get("eta")
        pct = min(99.9, 100 * (self.finished + self.downloaded) / whole)
        self.shown = round(max(self.shown or 0, pct), 1)

    def reset_progress(self) -> None:
        self.downloaded, self.total, self.speed, self.eta = 0, None, None, None
        self.expected, self.finished, self.shown = None, 0, None

    def step(self, start: float, end: float) -> None:
        """Begin the next part of the job, which fills the bar from `start` to `end` percent."""
        self.span = (start, end)
        self.reset_progress()

    def percent(self) -> float | None:
        if self.status == "done":
            return 100.0
        lo, hi = self.span
        if self.shown is None and lo == 0:
            return None  # working, amount unknown
        pct = round(lo + (hi - lo) * (self.shown or 0) / 100, 1)
        self.overall = max(self.overall or 0, pct)
        return self.overall

    def to_dict(self) -> dict:
        pct = self.percent()
        return {"id": self.id, "url": self.url, "mode": self.prefs.mode.value, "status": self.status,
                "title": self.title, "platform": self.platform, "percent": pct,
                "speed": self.speed, "eta": self.eta, "attempts": self.attempts,
                "error": self.error, "reason": self.reason, "files": self.files, "notes": self.notes,
                "thumbnail": self.thumbnail, "folder": self.folder, "frames": self.frames, "frame_opts": self.frame_opts, "only_framed": self.only_framed, "stage": self.stage,
                "local": self.source is not None}


DOWNLOAD_SHARE = 35.0  # of the bar, for a download that is then framed (framing takes longer)


class DownloadQueue:
    def __init__(self, engine: Engine, concurrency: int | None = None, retries: int | None = None):
        self.engine = engine
        self.retries = engine.config.retries if retries is None else retries
        self.forget_after = FORGET_AFTER
        self._pool = ThreadPoolExecutor(max_workers=max(1, concurrency or engine.config.concurrency))
        self._ids = itertools.count(1)
        self._jobs: dict[int, Job] = {}
        self._lock = threading.Lock()
        self._running = threading.Event()
        self._running.set()

    def add(self, url: str, prefs: Preferences | None = None, post=None, folder: str | None = None,
            frames: list[str] | None = None, frame_opts: dict | None = None, only_framed: bool = False) -> Job:
        """`post` may be a PostInfo already analysed for this URL, to skip re-analysis.
        `folder`: where this one goes (default: the download folder setting).
        `frames`: shapes to make from the saved video (see reframe.ASPECTS).
        `only_framed`: save only the framed versions; the video itself is downloaded to a
        private temporary folder and deleted once they are made."""
        shapes = [a for a in _framing().ASPECTS if a in frames] if frames else []
        job = Job(next(self._ids), url, prefs or Preferences(), folder=folder or self.engine.config.download_dir,
                  frames=shapes, frame_opts=_framing().options(frame_opts) if frames else {},
                  only_framed=only_framed and bool(shapes))
        job._post = post
        with self._lock:
            self._jobs[job.id] = job
        self._pool.submit(self._run, job)
        return job

    def add_file(self, path: str, frames: list[str], frame_opts: dict | None = None,
                 save_to: str | None = None, title: str | None = None) -> Job:
        """Frame a video that is already on this computer. The new versions go beside it.
        `save_to`: a video sent from the page into a private temporary folder: its framed versions
        go to this folder instead, and the temporary folder (with the sent copy) is deleted after."""
        p = Path(path)
        job = Job(next(self._ids), str(p), Preferences(), title=title or p.name, folder=save_to or str(p.parent),
                  frames=[a for a in _framing().ASPECTS if a in frames], source=str(p),
                  frame_opts=_framing().options(frame_opts), only_framed=bool(save_to))
        with self._lock:
            self._jobs[job.id] = job
        self._pool.submit(self._run, job)
        return job

    def jobs(self) -> list[Job]:
        with self._lock:
            now = time.monotonic()
            for job_id in [i for i, j in self._jobs.items() if j.status in ("done", "cancelled")
                           and now - (j.ended or now) >= self.forget_after]:
                del self._jobs[job_id]
            return list(self._jobs.values())

    def pause(self) -> None:
        """Queued jobs wait; running downloads finish their current file."""
        self._running.clear()

    def resume(self) -> None:
        self._running.set()

    @property
    def paused(self) -> bool:
        return not self._running.is_set()

    def cancel(self, job_id: int) -> bool:
        job = self._jobs.get(job_id)
        if job and job.status == "queued":
            job.status, job.ended = "cancelled", time.monotonic()
            return True
        return False

    def forget(self, job_id: int) -> bool:
        """Remove a download that has ended (failed, cancelled or saved) from the list now."""
        with self._lock:
            job = self._jobs.get(job_id)
            if job and job.status in TERMINAL:
                del self._jobs[job_id]
                return True
        return False

    def wait(self) -> None:
        while any(j.status not in TERMINAL for j in self.jobs()):
            time.sleep(0.2)

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)

    @staticmethod
    def _progress(job: Job):
        return job.progress

    def _frame(self, job: Job, videos: list[str], fail: bool) -> None:
        """Make the chosen shapes of these videos. `fail`: a framing problem fails the job (a file
        from this computer); otherwise the download is kept and the problem becomes a note."""
        job.status = "framing"
        job.step(DOWNLOAD_SHARE if not job.source else 0.0, 100.0)
        with _FRAMING:
            for n, path in enumerate(videos):
                def step(p, n=n):
                    job.shown = round(max(job.shown or 0, min(99.9, 100 * (n + p) / len(videos))), 1)
                try:
                    reframe = _framing()
                    made, notes = reframe.reframe(path, job.frames, progress=step, **reframe.options(job.frame_opts),
                                                  stage=lambda text: setattr(job, "stage", text))
                except Exception as e:  # noqa: BLE001 - reported, never crashes the queue
                    if fail:
                        raise
                    job.notes.append(f"Couldn't make the {', '.join(job.frames)} version: {e}")
                    continue
                job.files += [str(f) for f in made]
                job.notes += notes
        job.stage = None

    def _download_and_frame_only(self, job: Job, post) -> None:
        """Download into a private temporary folder, frame there, and move only the framed
        versions to the person's folder (in the same subfolders a normal download would use).
        If nothing could be framed (the video already has every chosen shape, or framing failed),
        the video itself is saved instead, so the download is never lost."""
        # resolve(): on macOS the temporary folder is reached through a link (/var -> /private/var),
        # and framing works with the real path.
        work = Path(tempfile.mkdtemp(prefix="o3in-frame-only-")).resolve()
        job.files = []  # nothing from an earlier, failed try
        try:
            res = self.engine.download(post, job.prefs, self._progress(job), root=str(work))
            job.notes = list(res.notes)
            downloaded = [str(f) for f in res.files]
            videos = [f for f in downloaded if _framing().is_video(f)]
            if videos:
                self._frame(job, videos, fail=False)
            made = [f for f in job.files if f not in downloaded]
            if not made:
                made = videos or downloaded
                if videos:
                    job.notes.append("No framed version was needed or made, so the video itself is saved.")
            job.files = [str(_move_into(Path(f), work, Path(job.folder))) for f in made]
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def _run(self, job: Job) -> None:
        self._running.wait()
        if job.status == "cancelled":
            return
        if job.source:
            sent = Path(job.source).parent if job.only_framed else None  # the private folder it was sent to
            error = None
            try:
                self._frame(job, [job.source], fail=True)
                if sent is not None:
                    made = [f for f in job.files if Path(f).resolve().parent == sent.resolve()]
                    if not made:  # the video already has every chosen shape
                        raise RuntimeError("Nothing to make: the video already has " + " and ".join(job.frames) + " shape.")
                    job.files = [str(_move_into(Path(f), sent, Path(job.folder))) for f in made]
            except Exception as e:  # noqa: BLE001
                error = str(e)
            finally:
                # Tidied up before the job counts as finished: whoever is told it's done (the page,
                # a test) never finds the sent copy still there.
                if sent is not None:
                    shutil.rmtree(sent, ignore_errors=True)
            if error is None:
                job.status, job.ended = "done", time.monotonic()
            else:
                job.status, job.error, job.reason = "failed", error, "error"
            return
        while True:
            job.attempts += 1
            try:
                job.status = "analysing"
                post = getattr(job, "_post", None) if job.attempts == 1 else None
                post = post or self.engine.analyse(job.url)
                job.title, job.platform = post.title or post.id, post.platform
                job.thumbnail = (post.thumbnails or [None])[0]
                job.status = "downloading"
                job.step(0.0, DOWNLOAD_SHARE if job.frames else 100.0)
                if job.only_framed:
                    self._download_and_frame_only(job, post)
                    job.status, job.ended = "done", time.monotonic()
                    return
                res = self.engine.download(post, job.prefs, self._progress(job), root=job.folder)
                job.files = [str(f) for f in res.files]
                job.notes = res.notes
                videos = [f for f in job.files if _framing().is_video(f)] if job.frames else []
                if videos:
                    self._frame(job, videos, fail=False)
                job.status, job.ended = "done", time.monotonic()
                return
            except EngineError as e:
                # Validation, quality and access errors are deterministic: do not retry.
                msg = str(e)
                transient = e.reason == "rate_limited" or any(
                    k in msg.lower() for k in ("timed out", "connection", "temporarily", "http error 5", "reset"))
                if not transient or job.attempts > self.retries:
                    job.status, job.error, job.reason = "failed", msg, e.reason
                    job.platform = job.platform or e.platform
                    return
            except Exception as e:  # network or tool failure during download
                reason = access.classify(str(e))
                if reason in access.NOT_PUBLIC or reason == "unavailable" or job.attempts > self.retries:
                    job.status, job.reason = "failed", reason
                    job.error = (str(self.engine._fail(reason, job.platform or "", access.clean(str(e))))
                                 if reason != "unsupported" else access.clean(str(e)))
                    return
            job.status = "queued"
            time.sleep(min(30, 2 ** job.attempts))
            self._running.wait()


def _move_into(path: Path, work: Path, dest: Path) -> Path:
    """Move a file made in the temporary folder to the same place under `dest`, never over an
    existing file: "Video (9x16).mp4" becomes "Video (9x16) 2.mp4" if that name is taken."""
    target = dest / path.resolve().relative_to(work.resolve())
    target.parent.mkdir(parents=True, exist_ok=True)
    n = 2
    while target.exists():
        target = target.with_name(f"{path.stem} {n}{path.suffix}")
        n += 1
    shutil.move(str(path), str(target))
    return target
