import json
import os
import sys
from typing import Any

from verify_app.config import Settings


def record(config: Settings, row: dict[str, Any], usage: dict[str, Any]) -> None:
    try:
        i = usage.get("input_tokens", usage.get("promptTokenCount"))
        o = usage.get("output_tokens", usage.get("candidatesTokenCount"))
        if type(i) is int and type(o) is int:
            row.update(input_tokens=i, output_tokens=o)
            if row["provider"] == "astra" and config.rates:
                row["estimated_cost_usd"] = (i * config.rates[0] + o * config.rates[1]) / 1e6
        searches = usage.get("server_tool_use", {}).get("web_search_requests")
        if type(searches) is int:
            row["web_searches"] = searches
        print(
            "Verify "
            + " ".join(
                f"{k}={row[k]}"
                for k in ("stage", "elapsed_s", "input_tokens", "output_tokens")
                if k in row
            ),
            file=sys.stderr,
        )
        with open(config.log, "a", opener=lambda p, f: os.open(p, f, 0o600)) as log:
            log.write(json.dumps(row) + "\n")
    except (OSError, ValueError, TypeError, AttributeError, OverflowError):
        pass


def emit(message: str) -> None:
    try:
        print(message, file=sys.stderr)
    except OSError:
        pass
