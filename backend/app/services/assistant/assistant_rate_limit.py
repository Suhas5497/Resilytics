from __future__ import annotations

from dataclasses import dataclass
import os


def _env_int(name: str, default: int, min_value: int, max_value: int) -> int:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return max(min_value, min(max_value, value))


@dataclass(frozen=True)
class AssistantRateLimitPolicy:
    window_seconds: int
    user_requests_per_window: int
    tenant_requests_per_window: int


def load_assistant_rate_limit_policy() -> AssistantRateLimitPolicy:
    window_seconds = max(10, _env_int("RATE_LIMIT_WINDOW_SECONDS", 60, 10, 3600))
    return AssistantRateLimitPolicy(
        window_seconds=window_seconds,
        user_requests_per_window=_env_int("ASSISTANT_CHAT_RATE_LIMIT_PER_MIN", 30, 1, 1000),
        tenant_requests_per_window=_env_int(
            "RATE_LIMIT_ASSISTANT_TENANT_REQUESTS_PER_WINDOW",
            200,
            1,
            5000,
        ),
    )
