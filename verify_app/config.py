import math
import os
import re
from collections.abc import Mapping
from pathlib import Path

DEFAULTS = {
    "deepseek": "deepseek-v4-pro",
    "gemini": "gemini-3.5-flash-lite",
    "claude": "claude-fable-5-2",
    "astra": "gpt-6.2-astra",
}
KEYS = dict(zip(DEFAULTS, ("DEEPSEEK", "GEMINI", "ANTHROPIC", "OPENAI"), strict=True))


def number(env: Mapping[str, str], key: str, default: int, lo: int, hi: int) -> int:
    value = str(env.get(key, default))
    if not value.isascii() or not value.isdigit() or len(value) > 9 or not lo <= int(value) <= hi:
        raise ValueError(key)
    return int(value)


class Settings:
    def __init__(self, env: Mapping[str, str] = os.environ) -> None:
        self.keys = {}
        self.models = {}
        self.prompts = {}
        root = Path(env.get("VERIFY_PROMPTS_DIR", "prompts"))
        for name, default in DEFAULTS.items():
            key = KEYS[name] + "_API_KEY"
            secret = env.get(key, "")
            if not re.fullmatch(r"[!-~]+", secret):
                raise ValueError(key)
            self.keys[name] = secret
            var = "OPENAI_LUNA_MODEL" if name == "astra" else name.upper() + "_MODEL"
            model = env.get(var, default)
            if not re.fullmatch(r"[\w.-]+", model):
                raise ValueError(var)
            self.models[name] = model
            path = root / ("complete.txt" if name == "astra" else name + "_critique.txt")
            try:
                prompt = path.read_text(encoding="utf8")
            except (OSError, UnicodeError):
                raise ValueError("VERIFY_PROMPTS_DIR") from None
            if not prompt.strip():
                raise ValueError("VERIFY_PROMPTS_DIR")
            self.prompts[name] = prompt
        if env.get("DEEPSEEK_WEB_SEARCH", "true") != "true":
            raise ValueError("DEEPSEEK_WEB_SEARCH")
        self.timeout = number(env, "VERIFY_STAGE_TIMEOUT_SECONDS", 1800, 60, 86400)
        self.poll = number(env, "VERIFY_POLL_WAIT_SECONDS", 100, 1, 100)
        self.log = env.get("VERIFY_LOG_FILE", "verify.log")
        self.rates: tuple[float, float] | None = (
            (8.0, 40.0) if self.models["astra"] == DEFAULTS["astra"] else None
        )
        a, b = "LUNA_INPUT_USD_PER_MTOK", "LUNA_OUTPUT_USD_PER_MTOK"
        if a in env or b in env:
            try:
                self.rates = (float(env[a]), float(env[b]))
                if not all(math.isfinite(x) and x >= 0 for x in self.rates):
                    raise ValueError
            except (KeyError, ValueError):
                raise ValueError("LUNA_INPUT_USD_PER_MTOK / LUNA_OUTPUT_USD_PER_MTOK") from None
