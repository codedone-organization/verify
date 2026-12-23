from verify_app.domain.contracts import Failure, Report

from .base import Json, Post
from .readers import sources


def claude(post: Post, model: str, system: str, text: str) -> Report:
    tools: list[dict] = [
        {
            "type": "web_" + kind + "_20260318",
            "name": "web_" + kind,
            "allowed_callers": ["direct"],
            "response_inclusion": "full",
        }
        for kind in ("search", "fetch")
    ]
    tools[1]["citations"] = {"enabled": True}
    history: list[Json] = [{"role": "user", "content": text}]
    body: Json = {
        "model": model,
        "system": system,
        "messages": history,
        "stream": True,
        "max_tokens": 128000,
        "output_config": {"effort": "low"},
        "tools": tools,
    }
    evidence = []
    texts = []
    for _ in range(64):
        result = post("claude", "https://api.anthropic.com/v1/messages", body)
        for block in result["content"]:
            if not isinstance(block, dict) or "type" not in block:
                raise Failure("INVALID_RESPONSE")
            if block["type"] == "text":
                if not isinstance(block.get("text"), str):
                    raise Failure("INVALID_RESPONSE")
                texts.append(block["text"])
            if block["type"] == "web_search_tool_result" and isinstance(block.get("content"), list):
                evidence.extend(block["content"])
        if result["stop_reason"] == "end_turn":
            if not sources(evidence):
                raise Failure("SEARCH_NOT_PERFORMED")
            return Report("".join(texts), sources(evidence))
        if result["stop_reason"] != "pause_turn":
            raise Failure("INCOMPLETE_RESPONSE")
        history.append({"role": "assistant", "content": result["content"]})
        if container := (result.get("container") or {}).get("id"):
            body["container"] = container
    raise Failure("CONTINUATION_LIMIT")
