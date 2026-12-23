from verify_app.domain.contracts import Report

from .base import Post
from .readers import responses


def generate(name: str, post: Post, model: str, system: str, text: str) -> Report:
    body: dict = {
        "model": model,
        "instructions": system,
        "input": text,
        "stream": True,
        "max_output_tokens": 128000,
        "reasoning": {"effort": "low"},
        "tools": [{"type": "web_search"}],
    }
    url = "https://api.deepseek.com/responses"
    if name == "astra":
        url = "https://api.openai.com/v1/responses"
        body.update(
            store=False,
            service_tier="default",
            text={"verbosity": "low"},
            truncation="disabled",
            tool_choice="required",
            include=["web_search_call.action.sources"],
        )
    return responses(post(name, url, body))
