import asyncio
import json
from time import monotonic

import httpx
import pytest
from anyio.from_thread import start_blocking_portal

from verify_app.config import KEYS, Settings
from verify_app.domain.contracts import Failure
from verify_app.infrastructure.http import Transport, lines
from verify_app.infrastructure.streams import decode
from verify_app.providers.claude import claude


@pytest.mark.parametrize(
    "raw,expected",
    [
        (
            '{"type":"response.completed","response":{"status":"completed","output":["ответ"]}}',
            True,
        ),
        ('{"type":"response.incomplete"}', False),
        ('{"type":"response.output_text.delta","delta":"partial"}', False),
    ],
)
def test_fragmented_stream(raw, expected):
    async def fragments():
        for byte in ("data: " + raw + "\r\n\r\n").encode():
            yield bytes([byte])

    coro = decode("astra", lines(fragments()), {})
    if expected:
        assert asyncio.run(coro)["output"] == ["ответ"]
    else:
        with pytest.raises(Failure, match="INCOMPLETE_RESPONSE"):
            asyncio.run(coro)


def test_claude_continuation():
    source = {"type": "web_search_tool_result", "content": [{"url": "https://example.org"}]}
    replies = [
        {"stop_reason": "pause_turn", "container": {"id": "one"}, "content": [source]},
        {"stop_reason": "end_turn", "content": [{"type": "text", "text": "done"}]},
    ]

    def post(name, url, body):
        if len(replies) == 1:
            assert body["messages"][-1] == {"role": "assistant", "content": [source]}
            assert body["container"] == "one"
        return replies.pop(0)

    result = claude(post, "model", "prompt", "data")
    assert result.text == "done" and result.sources[0]["url"] == "https://example.org"


def test_stalled_stream_cancelled(tmp_path):
    config = Settings(
        {key + "_API_KEY": "dummy" for key in KEYS.values()}
        | {"VERIFY_LOG_FILE": str(tmp_path / "log")}
    )

    class Stall(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b"data: {}\n\n"
            await asyncio.Event().wait()

        async def aclose(self):
            self.closed = True

    stream = Stall()
    with start_blocking_portal() as portal:
        client = httpx.AsyncClient(
            transport=httpx.MockTransport(lambda _: httpx.Response(200, stream=stream))
        )
        try:
            with pytest.raises(Failure, match="TIMEOUT"):
                Transport(config, client, portal).post(
                    "astra", "https://example.org", {}, deadline=monotonic() + 0.25
                )
            assert stream.closed
            assert json.loads((tmp_path / "log").read_text())["reason"] == "TIMEOUT"
        finally:
            portal.call(client.aclose)


def test_unwritable_log(s):
    s.log.mkdir()
    s.start()
    assert s.status["status"] == "completed" and len(s.calls) == 6
