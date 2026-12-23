from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event

from verify_app.domain.contracts import CRITICS, Report
from verify_app.domain.review_input import ReviewInput
from verify_app.jobs import JobStore
from verify_app.workflow.graph import ReviewPipeline


def test_three_critics_must_overlap():
    barrier = Barrier(3, timeout=5)

    def critic(data):
        barrier.wait()
        return Report("done", [])

    providers = dict.fromkeys(CRITICS, critic)
    providers["astra"] = lambda data: Report("final", [])
    assert ReviewPipeline(providers).review(ReviewInput("q", "a")).endswith("final")


def test_concurrent_delivery_joins_running_job():
    entered, release = Event(), Event()
    calls = []

    class Pipeline:
        def review(self, review, progress):
            calls.append(review)
            entered.set()
            assert release.wait(5)
            return "done"

    store = JobStore(Pipeline(), start_wait=0)
    review = ReviewInput("q", "a")
    try:
        with ThreadPoolExecutor(max_workers=8) as executor:
            results = list(executor.map(store.start, [review] * 8))
        assert entered.wait(5)
        assert len({r["job_id"] for r in results}) == 1 and calls == [review]
    finally:
        release.set()
        store.close()


def test_internal_error_is_never_retried():
    calls = []

    def broken(data):
        calls.append(1)
        raise KeyError("private")

    providers = dict.fromkeys(CRITICS, lambda data: Report("text", []))
    providers["astra"] = broken
    store = JobStore(ReviewPipeline(providers))
    try:
        result = store.start(ReviewInput("q", "a"))
        assert calls == [1] and result["status"] == "failed" and "private" not in str(result)
    finally:
        store.close()
