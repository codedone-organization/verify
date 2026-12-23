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
    """Ошибка провайдера с безопасным внутренним кодом."""


class AllFailed(Exception):
    """Исключение, если все критики завершились с ошибкой."""


class Rejected(ValueError):
    """Запрос отклонён бизнес-логикой до выполнения или при опросе задачи."""


class Evidence(TypedDict):
    """Источник, подтверждающий замечания критика."""

    url: str  # Ссылка на источник
    title: str  # Заголовок страницы или документа
    text: str  # Релевантный фрагмент текста


class ReviewDocument(TypedDict):
    """Документ ревью, передаваемый моделям и дополняемый критиками."""

    question: str  # Исходный вопрос пользователя
    answer: str  # Проверяемый ответ
    context: list[dict[str, str]]  # Предыдущие сообщения диалога
    context_complete: bool  # Передан ли контекст полностью
    as_of: str  # Временная метка актуальности в формате ISO-8601 (UTC)
    deepseek_critique: NotRequired[str]  # Текст критики от DeepSeek
    gemini_critique: NotRequired[str]  # Текст критики от Gemini
    claude_critique: NotRequired[str]  # Текст критики от Claude
    deepseek_sources: NotRequired[list[Evidence]]  # Источники DeepSeek
    gemini_sources: NotRequired[list[Evidence]]  # Источники Gemini
    claude_sources: NotRequired[list[Evidence]]  # Источники Claude


@dataclass(frozen=True)
class Report:
    """Нормализованный ответ модели с проверенным текстом и списком источников."""

    text: str  # Непустой текст ответа (не более 16 МиБ в UTF-8)
    sources: list[Evidence]  # Список источников, на которые опирается ответ

    def __post_init__(self) -> None:
        if not self.text.strip():
            raise Failure("EMPTY_RESPONSE")
        if len(self.text.encode()) > 16 * 1024**2:
            raise Failure("RESPONSE_TOO_LARGE")


StageObserver = Callable[[str], None]
Provider = Callable[[ReviewDocument], Report]


class Reviewer(Protocol):
    """Интерфейс конвейера ревью, принимающего входные данные и наблюдатель прогресса."""

    def review(self, review: ReviewInput, progress: StageObserver) -> str: ...
