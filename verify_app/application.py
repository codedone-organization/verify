from collections.abc import Iterator
from contextlib import contextmanager

import httpx
from anyio.from_thread import start_blocking_portal

from .config import Settings
from .domain.contracts import Reviewer
from .infrastructure.diagnostics import emit
from .infrastructure.http import Transport
from .infrastructure.review_lock import LockedReview
from .jobs import JobStore
from .providers.factory import build_providers
from .workflow.graph import ReviewPipeline


@contextmanager
def application(
    config: Settings,
    transport: httpx.AsyncBaseTransport | None = None,
    *,
    start_wait: float = 30,
    lock_path: str | None = None,
) -> Iterator[JobStore]:
    """Keep the HTTP loop alive until the last background review has drained."""
    with start_blocking_portal() as portal:
        client = httpx.AsyncClient(transport=transport, trust_env=False, follow_redirects=False)
        try:
            providers = build_providers(Transport(config, client, portal))
            pipeline: Reviewer = ReviewPipeline(providers, emit)
            if lock_path:
                pipeline = LockedReview(pipeline, lock_path)
            store = JobStore(pipeline, start_wait, config.poll)
            try:
                yield store
            finally:
                store.close()
        finally:
            portal.call(client.aclose)
