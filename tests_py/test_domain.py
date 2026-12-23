"""Executable Python coverage for the repository's review BDD scenarios."""

from verify_app.domain.review_input import ContextMessage, InvalidInput, ReviewInput


def done(store, **kwargs):
    question = kwargs.pop("question", "question?")
    answer = kwargs.pop("answer", "answer")
    result = store.start(ReviewInput(question, answer, **kwargs))
    if result["status"] == "pending":
        result = store.poll(result["job_id"], wait=10)
    return result


def test_review_on_demand_order_and_payload(provider_harness):
    calls, _, store = provider_harness
    result = done(
        store,
        context=(ContextMessage("user", "Earlier"),),
        context_complete=False,
        request_id="operation-1",
    )
    assert result["status"] == "completed"
    text = result["final_answer"]
    positions = [
        text.index("DeepSeek"),
        text.index("Gemini"),
        text.index("Claude"),
        text.index("Astra"),
    ]
    assert positions == sorted(positions)
    assert text.endswith("Astra final wording")
    critics = [payload for name, payload in calls if name != "astra"]
    assert len(critics) == 3 and all(p == critics[0] for p in critics)
    assert critics[0]["context_complete"] is False
    synthesis = next(payload for name, payload in calls if name == "astra")
    assert all(f"{name}_critique" in synthesis for name in ("deepseek", "gemini", "claude"))
    assert "request_id" not in critics[0]


def test_provider_failures_retry_and_preserve_other_critiques(provider_harness):
    calls, failures, store = provider_harness
    failures["gemini"] = 2
    result = done(store)
    assert result["status"] == "completed"
    assert "Gemini" not in result["final_answer"]
    assert "DeepSeek" in result["final_answer"] and "Claude" in result["final_answer"]
    assert sum(name == "gemini" for name, _ in calls) == 2


def test_all_critics_failed_skips_astra(provider_harness):
    calls, failures, store = provider_harness
    failures.update(deepseek=2, gemini=2, claude=2)
    result = done(store)
    assert result["status"] == "failed"
    assert result["error"]["code"] == "ALL_CRITIQUES_FAILED"
    assert not any(name == "astra" for name, _ in calls)


def test_request_id_replay_and_conflict(provider_harness):
    calls, _, store = provider_harness
    review = ReviewInput("question?", "answer", request_id="op-1")
    first = store.start(review)
    second = store.start(review)
    assert first["job_id"] == second["job_id"]
    assert store.poll(first["job_id"], wait=10)["status"] == "completed"
    count = len(calls)
    try:
        store.start(ReviewInput("question?", "different", request_id="op-1"))
    except ValueError as exc:
        assert "request_id already used" in str(exc)
    else:
        raise AssertionError("request ID conflict accepted")
    assert len(calls) == count


def test_invalid_input_is_rejected_before_pipeline():
    cases = [
        (" ", "answer", (), "question and answer must contain"),
        ("q", "answer", (ContextMessage("tool", "bad"),), "Invalid context role or content"),
        ("q", "answer", (ContextMessage("assistant", "answer"),), "Exclude current answer"),
        ("q", "x" * 200001, (), "question and answer must contain"),
    ]
    for question, answer, context, message in cases:
        try:
            ReviewInput(question, answer, context)
        except InvalidInput as exc:
            assert message in str(exc)
        else:
            raise AssertionError(f"expected rejection: {message}")


def test_exact_size_limit_and_default_context(provider_harness):
    calls, _, store = provider_harness
    result = done(store, question="q" * 200000)
    assert result["status"] == "completed"
    assert all(
        len(payload["question"].encode()) == 200000 for name, payload in calls if name != "astra"
    )
    assert all(payload["context"] == [] and payload["context_complete"] for name, payload in calls)


def test_astra_failure_keeps_critiques(provider_harness):
    calls, failures, store = provider_harness
    failures["astra"] = 2
    result = done(store)
    assert result["status"] == "completed"
    assert "Критика DeepSeek" in result["final_answer"]
    assert "Критика Gemini" in result["final_answer"]
    assert "Критика Claude" in result["final_answer"]
    assert "Итоговый ответ Astra" not in result["final_answer"]
    assert sum(name == "astra" for name, _ in calls) == 2


def test_unknown_job_is_not_restarted(provider_harness):
    calls, _, store = provider_harness
    try:
        store.poll("never-seen", wait=0)
    except ValueError as exc:
        assert "do not start a new paid review automatically" in str(exc)
    else:
        raise AssertionError("unknown job accepted")
    assert calls == []


def test_context_and_request_id_limits():
    for kwargs, expected in (
        ({"context": tuple(ContextMessage("user", "x") for _ in range(101))}, "too large"),
        ({"request_id": "x" * 129}, "too large"),
    ):
        try:
            ReviewInput("q", "a", **kwargs)
        except InvalidInput as exc:
            assert expected in str(exc)
        else:
            raise AssertionError("oversized input accepted")
