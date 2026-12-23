import asyncio
from contextlib import ExitStack
from pathlib import Path

import httpx
from wire import Wire

from verify_app.application import application
from verify_app.config import KEYS, Settings
from verify_app.mcp.compatibility import dispatch
from verify_app.mcp.server import create_server


class Session:
    def __init__(self, path):
        self.wire = Wire()
        self.log = Path(path) / "verify.log"
        self.keys = {key + "_API_KEY": "private-" + key for key in KEYS.values()}
        config = Settings(dict(self.keys, VERIFY_LOG_FILE=str(self.log)))
        self.stack = ExitStack()

        async def handler(request):
            return await asyncio.to_thread(self.wire, request)

        self.store = self.stack.enter_context(
            application(config, httpx.MockTransport(handler), start_wait=10)
        )
        self.mcp = create_server(self.store)
        self.args = {"question": "private-question", "answer": "private-answer"}
        self.calls = self.wire.calls
        self.inputs = self.wire.inputs
        self.before = 0

    def rpc(self, method, **params):
        req = {"jsonrpc": "2.0", "method": method, "params": params}
        if not method.startswith("notifications/"):
            req["id"] = 1
        self.reply = asyncio.run(dispatch(self.mcp, req))
        self.result = (self.reply or {}).get("result", {})
        self.status = self.result.get("structuredContent", {})
        self.text = self.result.get("content", [{}])[0].get("text", "")
        if "job_id" in self.status:
            self.job = self.status["job_id"]

    def start(self, **changes):
        self.rpc("tools/call", name="review_answer", arguments=self.args | changes)
        if not self.wire.release.is_set():
            assert self.wire.ready.wait(5)

    def poll(self):
        self.rpc("tools/call", name="get_review", arguments={"job_id": self.job})

    def slow(self):
        self.store.start_wait = self.store.poll_wait = 0
        self.wire.release.clear()

    def save(self):
        self.saved = self.status
        self.before = len(self.calls)

    def fail_all(self):
        self.wire.errors = {k: [401, 401] for k in ("DeepSeek", "Gemini", "Claude")}

    def close(self):
        self.wire.release.set()
        self.stack.close()
