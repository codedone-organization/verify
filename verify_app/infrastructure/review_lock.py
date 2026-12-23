import fcntl
from dataclasses import dataclass

from verify_app.domain.contracts import Reviewer, StageObserver
from verify_app.domain.review_input import ReviewInput


@dataclass
class LockedReview:
    inner: Reviewer
    path: str

    def review(self, review: ReviewInput, progress: StageObserver) -> str:
        with open(self.path, "rb") as guard:
            fcntl.flock(guard, fcntl.LOCK_SH | fcntl.LOCK_NB)
            return self.inner.review(review, progress)
