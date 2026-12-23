from functools import partial
from time import monotonic

from langchain_core.runnables import RunnableLambda

from verify_app.domain.contracts import Provider, Report, ReviewDocument
from verify_app.infrastructure.http import Transport

from .base import Post, messages
from .claude import claude
from .gemini import gemini
from .responses import generate


def run(data: ReviewDocument, *, name: str, client: Transport) -> Report:
    settings = client.config
    post: Post = partial(client.post, deadline=monotonic() + settings.timeout)
    model = settings.models[name]
    prompt = settings.prompts[name]
    if name == "gemini":
        return gemini(post, model, prompt, data)
    system, text = messages(prompt, data)
    if name == "claude":
        return claude(post, model, system, text)
    return generate(name, post, model, system, text)


def build_providers(client: Transport) -> dict[str, Provider]:
    return {
        name: RunnableLambda(partial(run, name=name, client=client), name=name).invoke
        for name in client.config.models
    }
