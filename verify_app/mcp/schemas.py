from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from verify_app.domain.review_input import ContextMessage, InvalidInput, ReviewInput


class Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class Message(Arguments):
    role: Literal["user", "assistant"]
    content: str


class ReviewArgs(Arguments):
    question: str
    answer: str
    context: list[Message] = Field(default_factory=list, max_length=100)
    context_complete: bool = True
    request_id: str = Field(default="", max_length=128)

    def review(self) -> ReviewInput:
        return ReviewInput(
            self.question,
            self.answer,
            tuple(ContextMessage(m.role, m.content) for m in self.context),
            self.context_complete,
            self.request_id,
        )


class PollArgs(Arguments):
    job_id: str = Field(min_length=1, max_length=128)

    def identifier(self) -> str:
        if len(self.job_id.encode()) > 128:
            raise InvalidInput("Invalid job_id")
        return self.job_id


def validation_message(error: ValidationError) -> str:
    issue = error.errors(include_input=False)[0]
    field = issue["loc"][0]
    if field == "job_id":
        return "Invalid job_id"
    if field == "context" and issue["type"] != "too_long":
        return "Invalid context role or content"
    if issue["type"] == "extra_forbidden":
        return "Unknown review argument"
    if field in ("question", "answer"):
        return "question and answer must be strings"
    if field == "context_complete":
        return "context_complete must be a boolean"
    if issue["type"] == "string_type":
        return "request_id must be a string"
    return "Context or request_id too large"
