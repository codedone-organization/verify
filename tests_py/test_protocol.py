import asyncio
import json
from io import BytesIO, StringIO
from threading import Event

from fastmcp import Client

from verify_app.mcp.stdio import serve


def test_native_client(s):
    async def interact():
        async with Client(s.mcp) as client:
            assert {t.name for t in await client.list_tools()} == {"review_answer", "get_review"}
            result = await client.call_tool("review_answer", s.args)
            assert result.structured_content["status"] == "completed"
            bad = await client.call_tool(
                "review_answer", s.args | {"context_complete": "false"}, raise_on_error=False
            )
            assert bad.is_error
            assert len(s.calls) == 6

    asyncio.run(interact())


def test_ping_while_poll_is_blocked(s):
    s.slow()
    s.start()
    s.store.poll_wait = 10
    entered = Event()
    poll = s.store.poll

    def observe(job_id):
        entered.set()
        return poll(job_id)

    s.store.poll = observe

    class Output(StringIO):
        def flush(self):
            if '"id": 2' in self.getvalue():
                assert entered.wait(5)
                s.wire.release.set()
            super().flush()

    requests = [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "get_review", "arguments": {"job_id": s.job}},
        },
        {"jsonrpc": "2.0", "id": 2, "method": "ping"},
    ]
    stream = BytesIO(b"".join(json.dumps(r).encode() + b"\n" for r in requests))
    output = Output()
    asyncio.run(serve(s.mcp, stream, output))
    ping, completed = map(json.loads, output.getvalue().splitlines())
    assert ping == {"jsonrpc": "2.0", "id": 2, "result": {}}
    assert completed["result"]["structuredContent"]["status"] == "completed"


def test_closed_schema_and_explicit_null(s):
    for change in (
        {"context": None},
        {"request_id": None},
        {"context_complete": 1},
        {"context": [{"role": "user", "content": "x", "extra": True}]},
    ):
        s.start(**change)
        assert s.result["isError"]
    assert s.calls == []
