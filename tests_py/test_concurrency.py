from verify_app.domain.contracts import Report
from verify_app.domain.review_input import ReviewInput


def test_slow_job_is_pending_deduplicated_and_poll_is_free():
    from threading import Event

    from verify_app.jobs import JobStore
    from verify_app.workflow.graph import ReviewPipeline

    release = Event()
    calls = []
    ready = Event()

    def call(name):
        def provider(_payload):
            calls.append(name)
            if len(calls) == 3:
                ready.set()
            if name == "deepseek":
                release.wait(timeout=5)
            return Report(name + " output", [])

        return provider

    store = JobStore(
        ReviewPipeline({name: call(name) for name in ("deepseek", "gemini", "claude", "astra")}),
        start_wait=0,
    )
    review = ReviewInput("question?", "answer")
    started = store.start(review)
    duplicate = store.start(review)
    assert started["status"] == "pending"
    assert duplicate["job_id"] == started["job_id"]
    assert duplicate["retry_after_seconds"] == 0
    try:
        store.start(ReviewInput("different?", "answer"))
    except ValueError as exc:
        assert "already running" in str(exc)
    else:
        raise AssertionError("concurrent paid review accepted")
    assert ready.wait(4)
    before = len(calls)
    pending = store.poll(started["job_id"], wait=0)
    assert pending["status"] == "pending" and len(calls) == before
    release.set()
    completed = store.poll(started["job_id"], wait=5)
    assert completed["status"] == "completed"
    assert store.poll(started["job_id"], wait=0)["final_answer"] == completed["final_answer"]

    store.close()
