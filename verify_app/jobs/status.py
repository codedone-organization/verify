from collections.abc import Callable
from concurrent.futures import Future
from concurrent.futures import wait as await_result
from dataclasses import dataclass
from threading import Lock
from typing import Literal, NotRequired, TypedDict

from verify_app.domain.contracts import AllFailed
from verify_app.domain.review_input import ReviewInput


class Progress:
    def __init__(self) -> None:
        self._lock = Lock()
        self._stage = "fable_critique"

    def set(self, stage: str) -> None:
        with self._lock:
            self._stage = stage

    def get(self) -> str:
        with self._lock:
            return self._stage


@dataclass
class Job:
    future: Future[str]
    review: ReviewInput
    started: float
    progress: Progress


class JobStatus(TypedDict):
    job_id: str
    status: Literal["pending", "completed", "failed"]
    stage: str
    message: NotRequired[str]
    elapsed_seconds: NotRequired[int]
    retry_after_seconds: NotRequired[int]
    error: NotRequired[dict[str, str]]
    final_answer: NotRequired[str]


def status(clock: Callable[[], float], job_id: str, job: Job, wait: float) -> JobStatus:
    if await_result([job.future], timeout=wait).not_done:
        return {
            "status": "pending",
            "job_id": job_id,
            "stage": job.progress.get(),
            "retry_after_seconds": 0,
            "elapsed_seconds": int(clock() - job.started),
            "message": "Poll get_review for this job_id.",
        }
    try:
        return {
            "status": "completed",
            "job_id": job_id,
            "stage": "validation",
            "final_answer": job.future.result(),
        }
    except AllFailed:
        code, message = "ALL_CRITIQUES_FAILED", "All critiques failed"
    except Exception:  # noqa: BLE001 - isolate unexpected errors at the public boundary
        code, message = "API_OR_PROTOCOL_ERROR", "Review failed"
    stage = job.progress.get()
    return {
        "status": "failed",
        "job_id": job_id,
        "stage": stage,
        "error": {"stage": stage, "code": code, "message": message},
    }
