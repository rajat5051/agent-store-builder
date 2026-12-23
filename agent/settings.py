"""Read config.txt (KEY=VALUE lines). Environment variables win over the file."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

CONFIG_FILE = Path(__file__).resolve().parent.parent / "config.txt"

HARD_MAX_ROUNDS = 5       # config.txt can lower these, never raise them
HARD_MAX_TOKENS = 500_000


@dataclass(frozen=True)
class Settings:
    api_key: str
    base_url: str
    model: str
    max_rounds: int = 5
    max_total_tokens: int = 100_000
    max_output_tokens: int = 16_000
    request_timeout: float = 240
    max_retries: int = 2
    max_minutes: float = 15
    price_in_per_million: float = 0.0
    price_out_per_million: float = 0.0
    workspace_id: str = ""


def load(path: Path | str = CONFIG_FILE) -> Settings:
    values: dict[str, str] = {}
    path = Path(path)
    if path.is_file():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                values[key.strip()] = value.strip().strip("\"'")

    def get(name: str, default: str = "") -> str:
        return os.environ.get(name) or values.get(name) or default

    base_url = get("LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    parts = urlsplit(base_url)
    local = parts.hostname in ("localhost", "127.0.0.1")
    if parts.scheme != "https" and not local:
        raise SystemExit("LLM_BASE_URL must use https (http is allowed only for localhost).")
    api_key, model = get("LLM_API_KEY"), get("LLM_MODEL")
    if not model or (not api_key and not local):
        raise SystemExit(f"Add your key to LLM_API_KEY (and a model name to LLM_MODEL) in {path}, save it, and run again.")

    def number(name: str, default: float, low: float, high: float) -> float:
        """Read a limit. A value outside the safe range is pulled back into it."""
        raw = get(name, str(default)).replace(",", "").replace("_", "")
        try:
            value = float(raw)
        except ValueError:
            raise SystemExit(f"{name} in {path} must be a number, not {raw!r}.") from None
        if value != value:
            raise SystemExit(f"{name} in {path} must be a number.")
        return min(max(value, low), high)

    return Settings(
        api_key, base_url, model,
        max_rounds=int(number("MAX_ROUNDS", 5, 1, HARD_MAX_ROUNDS)),
        max_total_tokens=int(number("MAX_TOTAL_TOKENS", 100_000, 5_000, HARD_MAX_TOKENS)),
        max_output_tokens=int(number("MAX_OUTPUT_TOKENS", 16_000, 2_000, 64_000)),
        request_timeout=number("REQUEST_TIMEOUT_SECONDS", 240, 10, 600),
        max_retries=int(number("MAX_RETRIES", 2, 0, 5)),
        max_minutes=number("MAX_MINUTES", 15, 1, 60),
        price_in_per_million=number("PRICE_IN_PER_MILLION", 0, 0, 10_000),
        price_out_per_million=number("PRICE_OUT_PER_MILLION", 0, 0, 10_000),
        workspace_id=get("ANTHROPIC_WORKSPACE_ID"),
    )
