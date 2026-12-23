from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
from time import monotonic
from uuid import uuid4

from verify_app.domain.contracts import Rejected, Reviewer
from verify_app.domain.review_input import ReviewInput

from .status import Job, JobStatus, Progress, status

MAX_JOBS = 8
JOB_TTL_SECONDS = 86400


class JobStore:
    def __init__(
        self,
        pipeline: Reviewer,
        start_wait: float = 30,
        poll_wait: float = 100,
        clock: Callable[[], float] = monotonic,
    ) -> None:
        self.pipeline = pipeline
        self.start_wait = start_wait
        self.poll_wait = poll_wait
        self.clock = clock
        self.jobs: dict[str, Job] = {}
        self.requests: dict[str, str] = {}
        self.lock = Lock()
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="verify-review")

    def _remove(self, key: str) -> None:
        del self.jobs[key]
        self.requests = {rid: jid for rid, jid in self.requests.items() if jid != key}

    def _expire(self) -> None:
        now = self.clock()
        for key, job in list(self.jobs.items()):
            if job.future.done() and now - job.started >= JOB_TTL_SECONDS:
                self._remove(key)

    def _select(self, review: ReviewInput) -> str:
        if key := self.requests.get(review.request_id):
            if self.jobs[key].review.identity() != review.identity():
                raise Rejected("request_id already used for different input")
            return key
        for key, job in self.jobs.items():
            if not job.future.done():
                if job.review.identity() == review.identity():
                    return key
                raise Rejected("A review is already running. Do not start another paid review.")
        if len(self.jobs) >= MAX_JOBS:
            self._remove(next(iter(self.jobs)))
        key = str(uuid4())
        progress = Progress()
        future = self.pool.submit(self.pipeline.review, review, progress.set)
        self.jobs[key] = Job(future, review, self.clock(), progress)
        return key

    def start(self, review: ReviewInput) -> JobStatus:
        with self.lock:
            self._expire()
            key = self._select(review)
            if review.request_id:
                self.requests[review.request_id] = key
            job = self.jobs[key]
        return status(self.clock, key, job, self.start_wait)

    def poll(self, job_id: str, wait: float | None = None) -> JobStatus:
        with self.lock:
            self._expire()
            job = self.jobs.get(job_id)
            if job is None:
                raise Rejected(
                    "Unknown or expired job ID; do not start a new paid review automatically"
                )
        return status(self.clock, job_id, job, self.poll_wait if wait is None else wait)

    def close(self) -> None:
        self.pool.shutdown()
