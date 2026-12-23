import asyncio
import json
import re
import time
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import httpx
from anyio.from_thread import BlockingPortal

from verify_app.config import Settings
from verify_app.domain.contracts import STAGES, Failure

from .diagnostics import record
from .streams import decode

Json = dict[str, Any]


async def bounded(response: httpx.Response) -> AsyncIterator[bytes]:
    size = 0
    async for chunk in response.aiter_bytes():
        size += len(chunk)
        if size > 96 * 1024**2:
            raise Failure("RESPONSE_TOO_LARGE")
        yield chunk


async def lines(chunks: AsyncIterator[bytes]) -> AsyncIterator[str]:
    pending = bytearray()
    async for chunk in chunks:
        rows = chunk.split(b"\n")
        for row in rows[:-1]:
            pending.extend(row)
            yield pending.rstrip(b"\r").decode()
            pending.clear()
        pending.extend(rows[-1])
    if pending:
        yield pending.decode()
    yield ""


class Transport:
    def __init__(self, config: Settings, client: httpx.AsyncClient, portal: BlockingPortal) -> None:
        self.config = config
        self.client = client
        self.portal = portal

    def post(self, name: str, url: str, body: Json, *, deadline: float) -> Json:
        return self.portal.call(self.request, name, url, body, deadline)

    async def request(self, name: str, url: str, body: Json, deadline: float) -> Json:
        start = time.monotonic()
        owner = "deepseek" if name == "search" else name
        key = self.config.keys[owner]
        headers = {"Authorization": "Bearer " + key}
        if name == "gemini":
            headers = {"x-goog-api-key": key}
        if name == "claude":
            headers = {"x-api-key": key, "anthropic-version": "2023-06-01"}
        usage: dict = {}
        row: dict = {
            "timestamp": datetime.now(UTC).isoformat(),
            "provider": name,
            "stage": STAGES[name],
            "model": self.config.models[owner] if name != "search" else "search",
            "reason": "API_OR_PROTOCOL_ERROR",
        }
        try:
            left = deadline - start
            if left <= 0:
                raise Failure("TIMEOUT")
            async with (
                asyncio.timeout(left),
                self.client.stream("POST", url, json=body, headers=headers, timeout=left) as r,
            ):
                row["http_status"] = r.status_code
                rid = r.headers.get("x-request-id", r.headers.get("request-id", ""))
                if re.fullmatch(r"[\w.-]{1,128}", rid) and not any(
                    k in rid for k in self.config.keys.values()
                ):
                    row["request_id"] = rid
                if not r.is_success:
                    raise Failure(f"HTTP_{r.status_code}")
                chunks = bounded(r)
                result = (
                    json.loads(b"".join([chunk async for chunk in chunks]))
                    if name == "search"
                    else await decode(name, lines(chunks), usage)
                )
                if not isinstance(result, dict):
                    raise Failure("INVALID_RESPONSE")
                if time.monotonic() > deadline:
                    raise Failure("TIMEOUT")
                row["reason"] = "completed"
                return result
        except (httpx.TimeoutException, TimeoutError):
            row["reason"] = "TIMEOUT"
            raise Failure("TIMEOUT") from None
        except httpx.HTTPError:
            row["reason"] = "TRANSPORT_ERROR"
            raise Failure("TRANSPORT_ERROR") from None
        except (
            json.JSONDecodeError,
            UnicodeError,
            KeyError,
            IndexError,
            AttributeError,
            TypeError,
        ):
            row["reason"] = "INVALID_RESPONSE"
            raise Failure("INVALID_RESPONSE") from None
        except Failure as exc:
            row["reason"] = str(exc)
            raise
        finally:
            row["elapsed_s"] = round(time.monotonic() - start, 3)
            await asyncio.to_thread(record, self.config, row, usage)
