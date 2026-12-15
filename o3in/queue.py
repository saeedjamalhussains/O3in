"""Download queue: concurrency, retries with backoff, pause/resume, cancel."""

from __future__ import annotations

import itertools
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from . import access
from .engine import Engine, EngineError
from .quality import Preferences

TERMINAL = {"done", "failed", "cancelled"}
# O3in keeps no download history: a saved or cancelled download leaves the queue this many
# seconds after it ends (time to see "Saved" and open its folder). Failed ones stay, to show why.
FORGET_AFTER = 10


@dataclass
class Job:
    id: int
    url: str
    prefs: Preferences
    status: str = "queued"  # queued|analysing|downloading|done|failed|cancelled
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
    _post: object = field(default=None, repr=False)
    # Progress over the whole download: a video and its sound, or every item of a carousel, are
    # separate files. Without this the bar would start again at 0% for each one.
    expected: int | None = None  # bytes of everything chosen, when the site says
    finished: int = 0  # bytes of the files already done
    shown: float | None = None  # the percent last shown; it never goes back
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

    def percent(self) -> float | None:
        if self.status == "done":
            return 100.0
        return self.shown  # None: working, amount unknown

    def to_dict(self) -> dict:
        pct = self.percent()
        return {"id": self.id, "url": self.url, "mode": self.prefs.mode.value, "status": self.status,
                "title": self.title, "platform": self.platform, "percent": pct,
                "speed": self.speed, "eta": self.eta, "attempts": self.attempts,
                "error": self.error, "reason": self.reason, "files": self.files, "notes": self.notes,
                "thumbnail": self.thumbnail, "folder": self.folder}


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

    def add(self, url: str, prefs: Preferences | None = None, post=None, folder: str | None = None) -> Job:
        """`post` may be a PostInfo already analysed for this URL, to skip re-analysis.
        `folder`: where this one goes (default: the download folder setting)."""
        job = Job(next(self._ids), url, prefs or Preferences(), folder=folder or self.engine.config.download_dir)
        job._post = post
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

    def _run(self, job: Job) -> None:
        self._running.wait()
        if job.status == "cancelled":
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
                job.reset_progress()
                res = self.engine.download(post, job.prefs, self._progress(job), root=job.folder)
                job.files = [str(f) for f in res.files]
                job.notes = res.notes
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

