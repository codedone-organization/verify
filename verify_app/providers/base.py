import json
from collections.abc import Callable
from typing import Any

from langchain_core.prompts import ChatPromptTemplate

Json = dict[str, Any]
Post = Callable[[str, str, Json], Json]
PROMPT = ChatPromptTemplate.from_messages([("system", "{instruction}"), ("human", "{document}")])


def messages(instruction: str, data: object) -> tuple[str, str]:
    system, user = PROMPT.format_messages(
        instruction=instruction, document=json.dumps(data, ensure_ascii=False)
    )
    return str(system.content), str(user.content)
