"""Decode provider SSE. Only terminal events can complete a response."""

import json
from collections.abc import AsyncIterator
from typing import Any

from verify_app.domain.contracts import Failure


async def events(lines: AsyncIterator[str]) -> AsyncIterator[dict[str, Any]]:
    data = []
    async for line in lines:
        if line.startswith("data:"):
            data.append(line[5:].lstrip())
        elif not line and data:
            raw = "\n".join(data)
            data = []
            if raw == "[DONE]":
                return
            event = json.loads(raw)
            if event.get("error"):
                raise Failure("STREAM_ERROR")
            yield event
    if data:
        raise Failure("INCOMPLETE_RESPONSE")


async def decode(name: str, lines: AsyncIterator[str], usage: dict[str, Any]) -> dict[str, Any]:
    message: dict[str, Any] = {}
    parts: list[dict[str, Any]] = []
    finished = False
    async for e in events(lines):
        kind = e.get("type")
        if name == "gemini":
            usage.update(e.get("usageMetadata", {}))
            for candidate in e.get("candidates", [])[:1]:
                parts.extend(candidate.get("content", {}).get("parts", []))
                if reason := candidate.get("finishReason"):
                    if reason != "STOP":
                        raise Failure("INCOMPLETE_RESPONSE")
                    finished = True
        elif name == "claude":
            if kind == "message_start":
                message = e["message"]
                usage.update(message.get("usage", {}))
            elif kind == "content_block_start":
                parts.append(e["content_block"])
            elif kind == "content_block_delta":
                delta = e["delta"]
                block = parts[e["index"]]
                if "text" in delta:
                    block["text"] = block.get("text", "") + delta["text"]
                if "citation" in delta:
                    block.setdefault("citations", []).append(delta["citation"])
                if "partial_json" in delta:
                    block["_json"] = block.get("_json", "") + delta["partial_json"]
                for key in ("thinking", "signature"):
                    if key in delta:
                        block[key] = block.get(key, "") + delta[key]
            elif kind == "content_block_stop":
                block = parts[e["index"]]
                if "_json" in block:
                    block["input"] = json.loads(block.pop("_json"))
            elif kind == "message_delta":
                message.update(e["delta"])
                usage.update(e.get("usage", {}))
            elif kind == "message_stop" and message.get("stop_reason"):
                return dict(message, content=parts)
        else:
            response = e.get("response", {})
            usage.update(response.get("usage") or {})
            if kind == "response.completed" and response.get("status") == "completed":
                if not isinstance(response, dict):
                    raise Failure("INVALID_RESPONSE")
                return response
            if kind in ("response.failed", "response.incomplete"):
                raise Failure("INCOMPLETE_RESPONSE")
    if finished:
        return {"parts": parts}
    raise Failure("INCOMPLETE_RESPONSE")
