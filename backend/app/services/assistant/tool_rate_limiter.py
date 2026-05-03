from __future__ import annotations

import os
import threading
import time

try:
    from redis import Redis
except Exception:  # noqa: BLE001
    Redis = None  # type: ignore[assignment]


def _env_int(name: str, default: int, minimum: int, maximum: int) -> int:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        parsed = int(raw)
    except ValueError:
        return default
    return max(minimum, min(maximum, parsed))


class ToolRateLimitExceeded(RuntimeError):
    pass


class AssistantToolRateLimiter:
    WINDOW_SECONDS = _env_int("ASSISTANT_TOOL_RATE_LIMIT_WINDOW_SECONDS", 60, 10, 3600)
    USER_LIMIT = _env_int("ASSISTANT_HEAVY_TOOL_USER_LIMIT", 8, 1, 1000)
    TENANT_LIMIT = _env_int("ASSISTANT_HEAVY_TOOL_TENANT_LIMIT", 40, 1, 5000)

    _client = None
    _attempted = False
    _memory_lock = threading.Lock()
    _memory_store: dict[str, tuple[int, float]] = {}

    @classmethod
    def _client_or_none(cls):
        if cls._attempted:
            return cls._client
        cls._attempted = True
        if Redis is None:
            cls._client = None
            return None
        redis_url = os.getenv("REDIS_URL", "").strip()
        if not redis_url:
            cls._client = None
            return None
        try:
            client = Redis.from_url(redis_url, decode_responses=True)
            client.ping()
            cls._client = client
            return client
        except Exception:  # noqa: BLE001
            cls._client = None
            return None

    @classmethod
    def check(cls, *, company_id: int, user_id: int | None, tool_name: str) -> None:
        now = time.time()
        user_key = f"assistant:tool:user:{user_id or 'anon'}:{tool_name}"
        tenant_key = f"assistant:tool:tenant:{company_id}:{tool_name}"
        client = cls._client_or_none()

        if client is not None:
            try:
                pipe = client.pipeline()
                pipe.incr(user_key)
                pipe.ttl(user_key)
                pipe.incr(tenant_key)
                pipe.ttl(tenant_key)
                user_count, user_ttl, tenant_count, tenant_ttl = pipe.execute()
                if int(user_count) == 1:
                    client.expire(user_key, cls.WINDOW_SECONDS)
                    user_ttl = cls.WINDOW_SECONDS
                if int(tenant_count) == 1:
                    client.expire(tenant_key, cls.WINDOW_SECONDS)
                    tenant_ttl = cls.WINDOW_SECONDS
                if int(user_count) > cls.USER_LIMIT:
                    raise ToolRateLimitExceeded(
                        f"Tool rate limit exceeded for user. retry_after={max(1, int(user_ttl) if int(user_ttl) > 0 else cls.WINDOW_SECONDS)}"
                    )
                if int(tenant_count) > cls.TENANT_LIMIT:
                    raise ToolRateLimitExceeded(
                        f"Tool rate limit exceeded for tenant. retry_after={max(1, int(tenant_ttl) if int(tenant_ttl) > 0 else cls.WINDOW_SECONDS)}"
                    )
                return
            except ToolRateLimitExceeded:
                raise
            except Exception:  # noqa: BLE001
                pass

        with cls._memory_lock:
            for key in (user_key, tenant_key):
                count, expires_at = cls._memory_store.get(key, (0, now + cls.WINDOW_SECONDS))
                if expires_at <= now:
                    count = 0
                    expires_at = now + cls.WINDOW_SECONDS
                count += 1
                cls._memory_store[key] = (count, expires_at)
                if key == user_key and count > cls.USER_LIMIT:
                    raise ToolRateLimitExceeded("Tool rate limit exceeded for user.")
                if key == tenant_key and count > cls.TENANT_LIMIT:
                    raise ToolRateLimitExceeded("Tool rate limit exceeded for tenant.")

    @classmethod
    def reset_for_tests(cls) -> None:
        with cls._memory_lock:
            cls._memory_store = {}
        cls._client = None
        cls._attempted = False
