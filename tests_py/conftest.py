"""BDD support fixtures."""

import pytest

from verify_app.domain.contracts import Failure, Report
from verify_app.jobs import JobStore
from verify_app.workflow.graph import ReviewPipeline


@pytest.fixture
def provider_harness():
    calls = []
    failures = {}

    def make(name):
        def call(payload):
            calls.append((name, payload))
            remaining = failures.get(name, 0)
            if remaining:
                failures[name] = remaining - 1
                raise Failure("HTTP_429")
            return Report(f"{name} review text" if name != "astra" else "Astra final wording", [])

        return call

    providers = {name: make(name) for name in ("deepseek", "gemini", "claude", "astra")}
    store = JobStore(ReviewPipeline(providers))
    yield calls, failures, store
    store.close()


@pytest.fixture
def s(tmp_path):
    from session import Session

    session = Session(tmp_path)
    try:
        yield session
    finally:
        session.close()
