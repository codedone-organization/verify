from verify_app.domain.contracts import Evidence, Failure, Report

from .base import Json


def sources(items: list[Json]) -> list[Evidence]:
    result: dict[str, Evidence] = {}
    if not isinstance(items, list):
        raise Failure("INVALID_RESPONSE")
    for item in items:
        if not isinstance(item, dict):
            raise Failure("INVALID_RESPONSE")
        url = item.get("url", "")
        if (
            not isinstance(url, str)
            or not url.startswith(("http://", "https://"))
            or len(url) > 4096
        ):
            continue
        excerpt = next(
            (
                item[k]
                for k in ("content", "summary", "snippet", "cited_text")
                if isinstance(item.get(k), str) and item[k]
            ),
            "",
        )
        result.setdefault(
            url, {"url": url, "title": str(item.get("title", ""))[:500], "text": excerpt[:10000]}
        )
        if len(result) >= 100:
            break
    return list(result.values())


def responses(result: Json) -> Report:
    searched = False
    evidence: list[Json] = []
    texts = []
    if not isinstance(result.get("output"), list):
        raise Failure("INVALID_RESPONSE")
    for item in result["output"]:
        if not isinstance(item, dict) or not item.get("type"):
            raise Failure("INVALID_RESPONSE")
        action = item.get("action") or {}
        if not isinstance(action, dict):
            raise Failure("INVALID_RESPONSE")
        if (
            item["type"] == "web_search_call"
            and item.get("status") == "completed"
            and action.get("type") == "search"
        ):
            searched = True
            evidence.extend(action.get("sources") or [])
        if item["type"] == "message":
            if item.get("status", "completed") != "completed":
                raise Failure("INCOMPLETE_RESPONSE")
            if not isinstance(item.get("content"), list):
                raise Failure("INVALID_RESPONSE")
            for part in item["content"]:
                if not isinstance(part, dict) or not part.get("type"):
                    raise Failure("INVALID_RESPONSE")
                if part["type"] == "output_text":
                    if not isinstance(part.get("text"), str):
                        raise Failure("INVALID_RESPONSE")
                    texts.append(part["text"])
                    evidence.extend(part.get("annotations") or [])
    if not searched:
        raise Failure("SEARCH_NOT_PERFORMED")
    return Report("".join(texts), sources(evidence))
