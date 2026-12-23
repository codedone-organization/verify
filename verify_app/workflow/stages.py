from collections.abc import Callable, Mapping

from verify_app.domain.contracts import CRITICS, STAGES, Failure, Provider, Report, ReviewDocument


def attempt(
    provider: Provider, name: str, data: ReviewDocument, emit: Callable[[str], None]
) -> Report | None:
    stage = STAGES[name]
    for n in range(2):
        try:
            result = provider(data)
        except Failure as exc:
            emit(f"Verify failure stage={stage} code={exc}")
            if not n:
                emit(f"Verify retry stage={stage} retry=1")
        else:
            emit(f"Verify stage={stage} status=completed")
            return result
    return None


def render(critiques: Mapping[str, Report], answer: Report | None) -> str:
    sections = [
        f"## Критика {label}\n\n{critiques[key].text}"
        for key, label in CRITICS.items()
        if key in critiques
    ]
    if answer:
        sections.append("## Итоговый ответ Astra\n\n" + answer.text)
    return "\n\n".join(sections)
