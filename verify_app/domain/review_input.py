"""Validated review domain types."""

from dataclasses import dataclass

MAX_TEXT_BYTES = 200_000
MAX_CONTEXT_BYTES = 400_000
MAX_CONTEXT_MESSAGES = 100


class InvalidInput(ValueError):
    """Input rejected before provider calls."""


@dataclass(frozen=True)
class ContextMessage:
    role: str
    content: str


@dataclass(frozen=True)
class ReviewInput:
    question: str
    answer: str
    context: tuple[ContextMessage, ...] = ()
    context_complete: bool = True
    request_id: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.question, str) or not isinstance(self.answer, str):
            raise InvalidInput("question and answer must be strings")
        for value in (self.question, self.answer):
            size = len(value.encode("utf-8"))
            if not value.strip() or size > MAX_TEXT_BYTES:
                raise InvalidInput("question and answer must contain 1–200000 UTF-8 bytes each")
        if not isinstance(self.request_id, str):
            raise InvalidInput("request_id must be a string")
        if len(self.context) > MAX_CONTEXT_MESSAGES or len(self.request_id.encode()) > 128:
            raise InvalidInput("Context or request_id too large")
        total = 0
        for message in self.context:
            if (
                message.role not in {"user", "assistant"}
                or not isinstance(message.content, str)
                or not message.content.strip()
                or len(message.content.encode()) > MAX_TEXT_BYTES
            ):
                raise InvalidInput("Invalid context role or content")
            if message.role == "assistant" and (
                message.content == self.answer
                or (len(self.answer.encode()) >= 80 and self.answer in message.content)
            ):
                raise InvalidInput("Exclude current answer from context: it has its own field")
            total += len(message.content.encode("utf-8"))
        if total > MAX_CONTEXT_BYTES:
            raise InvalidInput("Context exceeds 400000 UTF-8 bytes")
        if not isinstance(self.context_complete, bool):
            raise InvalidInput("context_complete must be a boolean")

    def identity(self) -> tuple[str, str, tuple[ContextMessage, ...], bool]:
        return (self.question, self.answer, self.context, self.context_complete)
