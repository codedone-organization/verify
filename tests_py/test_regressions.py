import json
from threading import Event

import pytest

from verify_app.domain.review_input import ContextMessage, InvalidInput, ReviewInput
from verify_app.jobs import JobStore


def test_new_operation_refreshes_finished_answer(s):
    s.start(request_id="first")
    first = s.job
    s.start(request_id="next")
    assert s.job != first and len(s.calls) == 12


def test_expiry_removes_id(provider_harness):
    _, _, store = provider_harness
    store.clock = lambda: 0
    review = ReviewInput("q", "a", request_id="once")
    first = store.start(review)
    store.clock = lambda: 86401
    with pytest.raises(ValueError, match="expired"):
        store.poll(first["job_id"])
    assert store.start(review)["job_id"] != first["job_id"]


def test_eviction(provider_harness):
    _, _, store = provider_harness
    for i in range(9):
        store.start(ReviewInput(str(i), "a", request_id=str(i)))
    assert len(store.jobs) == 8 and "0" not in store.requests


def test_repeat_whole_gemini_stage(s):
    s.wire.errors["Grounded"] = [429]
    s.start()
    assert s.calls.count("Search") == s.calls.count("Gemini") == s.calls.count("Grounded") == 2
    assert "Gemini text" in s.text and len(s.calls) == 9


def test_usage_and_cost(s):
    s.start()
    rows = [json.loads(line) for line in s.log.read_text().splitlines()]
    assert len(rows) == 6 and rows[-1]["estimated_cost_usd"] == 0.0012
    assert all(r["http_status"] == 200 for r in rows)


def test_utf8_echo():
    answer = "я" * 40
    with pytest.raises(InvalidInput, match="Exclude"):
        ReviewInput("q", answer, (ContextMessage("assistant", "prefix" + answer),))


def test_pending_synthesis_and_private_failure():
    started, finish = Event(), Event()

    class Broken:
        def review(self, review, progress):
            progress("luna")
            started.set()
            finish.wait(5)
            raise TimeoutError("secret")

    store = JobStore(Broken(), start_wait=0)
    try:
        job = store.start(ReviewInput("q", "a"))["job_id"]
        assert started.wait(5)
        assert store.poll(job, 0)["stage"] == "luna"
        finish.set()
        status = store.poll(job, 5)
        assert status["status"] == "failed" and "secret" not in str(status)
    finally:
        finish.set()
        store.close()
