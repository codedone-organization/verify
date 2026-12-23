import json
from threading import Event

import httpx


def stream(events):
    return httpx.Response(
        200, text="".join("data: " + json.dumps(event) + "\n\n" for event in events)
    )


def success(name):
    source = {"url": "https://example.org/source", "title": "Evidence", "type": "web_search_result"}
    text = name + " text"
    if name == "Search":
        return httpx.Response(200, json={"results": [source]})
    if name in ("Gemini", "Grounded"):
        return stream(
            [
                {
                    "candidates": [
                        {
                            "finishReason": "STOP",
                            "content": {
                                "parts": [{"text": "lookup" if name == "Gemini" else "Gemini text"}]
                            },
                        }
                    ]
                }
            ]
        )
    if name == "Claude":
        return stream(
            [
                {"type": "message_start", "message": {}},
                {
                    "type": "content_block_start",
                    "content_block": {"type": "web_search_tool_result", "content": [source]},
                },
                {"type": "content_block_start", "content_block": {"type": "text", "text": text}},
                {"type": "message_delta", "delta": {"stop_reason": "end_turn"}},
                {"type": "message_stop"},
            ]
        )
    return stream(
        [
            {
                "type": "response.completed",
                "response": {
                    "status": "completed",
                    "usage": {"input_tokens": 100, "output_tokens": 10},
                    "output": [
                        {
                            "type": "web_search_call",
                            "status": "completed",
                            "action": {"type": "search", "sources": [source]},
                        },
                        {"type": "message", "content": [{"type": "output_text", "text": text}]},
                    ],
                },
            }
        ]
    )


class Wire:
    def __init__(self):
        self.calls = []
        self.inputs = {}
        self.errors = {}
        self.release = Event()
        self.release.set()
        self.ready = Event()

    def __call__(self, request):
        body = json.loads(request.content)
        if request.url.host == "generativelanguage.googleapis.com":
            data = json.loads(body["contents"][0]["parts"][0]["text"])
            name = "Grounded" if "web_search_results" in data else "Gemini"
        elif request.url.host == "api.anthropic.com":
            name = "Claude"
            data = json.loads(body["messages"][0]["content"])
        elif request.url.path.endswith("/search"):
            name, data = "Search", body
        else:
            name = "Astra" if request.url.host == "api.openai.com" else "DeepSeek"
            data = json.loads(body["input"])
        self.inputs[name] = data
        self.calls.append(name)
        if name == "Claude" and not self.release.is_set():
            self.ready.set()
            if not self.release.wait(15):
                raise TimeoutError
        errors = self.errors.get(name, [])
        if errors:
            error = errors.pop()
            if error == "timeout":
                raise httpx.ReadTimeout("private")
            if error == "cut":
                return stream([{"type": "response.output_text.delta", "delta": "partial"}])
            return httpx.Response(error)
        return success(name)


EXPECTED = "## Критика DeepSeek\n\nDeepSeek text\n\n## Критика Gemini\n\nGemini text\n\n## Критика Claude\n\nClaude text\n\n## Итоговый ответ Astra\n\nAstra text"
