from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from operator import or_
from typing import Annotated, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from verify_app.domain.contracts import (
    CRITICS,
    AllFailed,
    Provider,
    Report,
    ReviewDocument,
    StageObserver,
)
from verify_app.domain.review_input import ReviewInput

from .stages import attempt, render


@dataclass(frozen=True)
class Context:
    progress: StageObserver


class Output(TypedDict):
    final: str


class State(TypedDict, total=False):
    data: ReviewDocument
    critiques: Annotated[dict[str, Report], or_]
    answer: Report | None
    final: str


def finish(state: State) -> Output:
    return {"final": render(state["critiques"], state["answer"])}


class ReviewPipeline:
    def __init__(
        self, providers: Mapping[str, Provider], emit: Callable[[str], None] = lambda _: None
    ) -> None:
        self.providers = providers
        self.emit = emit
        builder = StateGraph(State, context_schema=Context, output_schema=Output)
        for name in CRITICS:
            builder.add_node(name, self.critic(name))
            builder.add_edge(START, name)
        builder.add_node("synthesize", self.synthesize)
        builder.add_node("render", finish)
        builder.add_edge(list(CRITICS), "synthesize")
        builder.add_edge("synthesize", "render")
        builder.add_edge("render", END)
        self.graph = builder.compile()

    def critic(self, name: str) -> Callable[[State], State]:
        def run(state: State) -> State:
            value = attempt(self.providers[name], name, state["data"], self.emit)
            return State(critiques={name: value} if value else {})

        return run

    def synthesize(self, state: State, runtime: Runtime[Context]) -> State:
        critiques = state["critiques"]
        if not critiques:
            raise AllFailed
        payload = state["data"].copy()
        if d := critiques.get("deepseek"):
            payload["deepseek_critique"] = d.text
            payload["deepseek_sources"] = d.sources
        if g := critiques.get("gemini"):
            payload["gemini_critique"] = g.text
            payload["gemini_sources"] = g.sources
        if c := critiques.get("claude"):
            payload["claude_critique"] = c.text
            payload["claude_sources"] = c.sources
        runtime.context.progress("luna")
        return State(answer=attempt(self.providers["astra"], "astra", payload, self.emit))

    def review(self, review: ReviewInput, progress: StageObserver = lambda _: None) -> str:
        data = ReviewDocument(
            question=review.question,
            answer=review.answer,
            context=[asdict(m) for m in review.context],
            context_complete=review.context_complete,
            as_of=datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        )
        output: Output = self.graph.invoke(State(data=data), context=Context(progress))
        return output["final"]
