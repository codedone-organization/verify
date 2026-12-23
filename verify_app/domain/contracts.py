from collections.abc import Callable
from dataclasses import dataclass
from typing import NotRequired, Protocol, TypedDict

from .review_input import ReviewInput

STAGES = {
    "deepseek": "deepseek_critique",
    "gemini": "gemini_critique",
    "claude": "fable_critique",
    "astra": "luna",
    "search": "gemini_critique",
}
CRITICS = {"deepseek": "DeepSeek", "gemini": "Gemini", "claude": "Claude"}


class Failure(Exception):
    """Provider failure with a safe internal code."""


class AllFailed(Exception):
    pass


class Rejected(ValueError):
    pass


class Evidence(TypedDict):
    url: str
    title: str
    text: str


class ReviewDocument(TypedDict):
    question: str
    answer: str
    context: list[dict[str, str]]
    context_complete: bool
    as_of: str
    deepseek_critique: NotRequired[str]
    gemini_critique: NotRequired[str]
    claude_critique: NotRequired[str]
    deepseek_sources: NotRequired[list[Evidence]]
    gemini_sources: NotRequired[list[Evidence]]
    claude_sources: NotRequired[list[Evidence]]


@dataclass(frozen=True)
class Report:
    text: str
    sources: list[Evidence]

    def __post_init__(self) -> None:
        if not self.text.strip():
            raise Failure("EMPTY_RESPONSE")
        if len(self.text.encode()) > 16 * 1024**2:
            raise Failure("RESPONSE_TOO_LARGE")


StageObserver = Callable[[str], None]
Provider = Callable[[ReviewDocument], Report]


class Reviewer(Protocol):
    def review(self, review: ReviewInput, progress: StageObserver) -> str: ...
