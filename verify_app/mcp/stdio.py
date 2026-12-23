import asyncio
import json
import os
import sys
from pathlib import Path
from typing import BinaryIO, TextIO

from fastmcp import FastMCP

from .compatibility import INFO, LIMIT, dispatch, error


def frame(stream: BinaryIO) -> bytes | None:
    line = stream.readline(LIMIT + 1)
    if len(line) > LIMIT and not line.endswith(b"\n"):
        while line and not line.endswith(b"\n"):
            line = stream.readline(LIMIT)
        return None
    return line


async def serve(mcp: FastMCP, stream: BinaryIO | None = None, out: TextIO | None = None) -> None:
    """Allow ping during long polls. JSON-RPC correlates out-of-order replies by id."""
    if stream is None:
        stream = sys.stdin.buffer
    if out is None:
        out = sys.stdout
    if ready := os.getenv("VERIFY_READY_FILE"):
        discovery = await dispatch(mcp, {"jsonrpc": "2.0", "id": 0, "method": "tools/list"})
        if discovery is None or {tool["name"] for tool in discovery["result"]["tools"]} != {
            "review_answer",
            "get_review",
        }:
            raise RuntimeError("MCP discovery failed")
        path = Path(ready)
        temp = path.with_suffix(".tmp")
        temp.write_text(f"{os.getpid()} {Path.cwd()} {INFO['version']}\n")
        temp.replace(path)
    slots = asyncio.Semaphore(16)
    writer = asyncio.Lock()

    async def respond(line: bytes | None) -> None:
        try:
            identifier = None
            reply: dict | None
            try:
                if line is None:
                    reply = error(None, -32600, "Frame too large")
                else:
                    request = json.loads(line)
                    if isinstance(request, dict):
                        identifier = request.get("id")
                    reply = await dispatch(mcp, request)
            except (json.JSONDecodeError, UnicodeError, RecursionError):
                reply = error(None, -32700, "Parse error")
            except Exception:  # noqa: BLE001 - never expose provider exceptions on stdout
                reply = error(identifier, -32603, "Internal error")
            if reply:
                async with writer:
                    await asyncio.to_thread(print, json.dumps(reply), file=out, flush=True)
        finally:
            slots.release()

    async with asyncio.TaskGroup() as group:
        while True:
            await slots.acquire()
            line = await asyncio.to_thread(frame, stream)
            if line == b"":
                break
            group.create_task(respond(line))
