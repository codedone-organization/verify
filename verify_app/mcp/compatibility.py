"""Compatibility framing for pre-initialize discovery and Verify's JSON-RPC errors."""

from typing import Any

from fastmcp import FastMCP

Json = dict[str, Any]

VERSIONS = ["2026-07-28", "2025-11-25", "2025-06-18", "2025-03-26"]
INFO = {"name": "Verify", "version": "3.1.0"}
LIMIT = 2**21


def error(i: object, code: int, message: str) -> Json:
    return {"jsonrpc": "2.0", "id": i, "error": {"code": code, "message": message}}


def invalid(text: str) -> Json:
    return {"isError": True, "content": [{"type": "text", "text": text}]}


async def call(mcp: FastMCP, name: str, args: object) -> Json:
    if not isinstance(args, dict):
        return invalid("Invalid arguments")
    result = await mcp.call_tool(name, args)
    payload: Json = {
        "content": [
            block.model_dump(mode="json", by_alias=True, exclude_none=True)
            for block in result.content
        ],
        "isError": result.is_error,
    }
    if result.structured_content is not None:
        payload["structuredContent"] = result.structured_content
    return payload


async def dispatch(mcp: FastMCP, req: object) -> Json | None:
    if (
        not isinstance(req, dict)
        or req.get("jsonrpc") != "2.0"
        or not isinstance(req.get("method"), str)
    ):
        return error(None, -32600, "Invalid Request")
    if "id" not in req:
        return None
    i = req["id"]
    if type(i) not in (int, str):
        return error(None, -32600, "Invalid Request")
    method = req["method"]
    p = req.get("params", {})
    if not isinstance(p, dict) or not isinstance(p.get("_meta", {}), dict):
        return error(i, -32602, "Invalid params")
    version = p.get("_meta", {}).get("io.modelcontextprotocol/protocolVersion")
    if "io.modelcontextprotocol/protocolVersion" in p.get("_meta", {}) and version not in VERSIONS:
        return error(i, -32602, "Unsupported protocol version")
    caps: dict = {"tools": {}}
    result: dict = {}
    if method == "initialize":
        v = p.get("protocolVersion")
        result = {
            "protocolVersion": v if v in VERSIONS[1:] else VERSIONS[1],
            "serverInfo": INFO,
            "capabilities": caps,
        }
    elif method == "server/discover":
        result = {
            "supportedVersions": VERSIONS,
            "capabilities": caps,
            "_meta": {"io.modelcontextprotocol/serverInfo": INFO},
        }
    elif method == "tools/list":
        tools = {
            t.name: t.to_mcp_tool().model_dump(mode="json", by_alias=True, exclude_none=True)
            for t in await mcp.list_tools()
        }
        result = {"tools": [tools["review_answer"], tools["get_review"]]}
    elif method == "tools/call":
        if p.get("name") not in ("review_answer", "get_review"):
            return error(i, -32602, "Unknown tool")
        result = await call(mcp, p["name"], p.get("arguments", {}))
    elif method != "ping":
        return error(i, -32601, "Method not found")
    if version == VERSIONS[0]:
        result["resultType"] = "complete"
    return {"jsonrpc": "2.0", "id": i, "result": result}
