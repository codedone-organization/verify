import asyncio
import json
from typing import Any

from fastmcp import FastMCP
from fastmcp.tools import Tool, ToolResult
from pydantic import PrivateAttr, ValidationError

from verify_app.domain.contracts import Rejected
from verify_app.domain.review_input import InvalidInput
from verify_app.jobs import JobStore
from verify_app.jobs.status import JobStatus

from .schemas import PollArgs, ReviewArgs, validation_message


class ReviewTool(Tool):
    """FastMCP entry point shared by native clients and the tunnel adapter."""

    _store: JobStore = PrivateAttr()
    _schema: type[ReviewArgs] | type[PollArgs] = PrivateAttr()

    @classmethod
    def bind(
        cls, store: JobStore, name: str, schema: type[ReviewArgs] | type[PollArgs], description: str
    ) -> "ReviewTool":
        read = schema is PollArgs
        tool = cls(
            name=name,
            description=description,
            parameters=schema.model_json_schema(),
            annotations={
                "readOnlyHint": read,
                "destructiveHint": False,
                "openWorldHint": not read,
                "idempotentHint": read,
            },
        )
        tool._store = store
        tool._schema = schema
        return tool

    async def run(self, arguments: dict[str, Any]) -> ToolResult:
        try:
            args = self._schema.model_validate(arguments)
            status: JobStatus
            if isinstance(args, ReviewArgs):
                status = await asyncio.to_thread(self._store.start, args.review())
            else:
                status = await asyncio.to_thread(self._store.poll, args.identifier())
        except ValidationError as exc:
            message = validation_message(exc) if self._schema is ReviewArgs else "Invalid job_id"
            return ToolResult(content=message, is_error=True)
        except (InvalidInput, Rejected) as exc:
            return ToolResult(content=str(exc), is_error=True)
        return ToolResult(
            content=status.get("final_answer") or json.dumps(status, ensure_ascii=False),
            structured_content=status,
            is_error=status["status"] == "failed",
        )


def create_server(store: JobStore) -> FastMCP:
    server = FastMCP("Verify", version="3.1.0")
    server.add_tool(
        ReviewTool.bind(
            store,
            "review_answer",
            ReviewArgs,
            "Paid parallel DeepSeek, Gemini and Claude critiques and Astra final answer. "
            "Question and answer up to 200000 UTF-8 bytes each. Exclude the answer from context. "
            "Reuse request_id for redelivery. Poll pending jobs with get_review.",
        )
    )
    server.add_tool(
        ReviewTool.bind(
            store,
            "get_review",
            PollArgs,
            "Poll an existing review for up to 100 seconds without new model calls.",
        )
    )
    return server
