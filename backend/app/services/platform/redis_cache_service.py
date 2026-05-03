from __future__ import annotations

import json
import logging
import os
import threading
import time
from typing import Any, Dict

logger = logging.getLogger(__name__)

try:
    from redis import Redis
except Exception:  # noqa: BLE001
    Redis = None  # type: ignore[assignment]


class RedisCacheService:
    """
    Redis-first cache with safe in-process fallback.
    """

    _memory_store: Dict[str, tuple[float, str]] = {}
    _memory_lock = threading.Lock()
    _client = None
    _client_attempted = False

    @classmethod
    def reset_for_tests(cls) -> None:
        cls._client = None
        cls._client_attempted = False
        with cls._memory_lock:
            cls._memory_store = {}

    @classmethod
    def _client_or_none(cls):
        if cls._client_attempted:
            return cls._client
        cls._client_attempted = True

        if Redis is None:
            cls._client = None
            return None

        redis_url = os.getenv("REDIS_URL", "redis://localhost:6379/0").strip()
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
    def get_json(cls, key: str) -> Any | None:
        client = cls._client_or_none()
        if client is not None:
            try:
                payload = client.get(key)
                return json.loads(payload) if payload else None
            except Exception as exc:  # noqa: BLE001
                logger.warning("Redis get_json failed for key %r, falling back to in-memory: %s", key, exc)
                # intentionally swallowed — non-critical cache path

        now = time.time()
        with cls._memory_lock:
            row = cls._memory_store.get(key)
            if row is None:
                return None
            expires_at, payload = row
            if expires_at <= now:
                cls._memory_store.pop(key, None)
                return None
        try:
            return json.loads(payload)
        except json.JSONDecodeError:
            return None

    @classmethod
    def set_json(cls, key: str, value: Any, ttl_seconds: int = 120) -> None:
        ttl_seconds = max(5, int(ttl_seconds))
        payload = json.dumps(value, sort_keys=True)

        client = cls._client_or_none()
        if client is not None:
            try:
                client.setex(key, ttl_seconds, payload)
                return
            except Exception as exc:  # noqa: BLE001
                logger.warning("Redis set_json failed for key %r, falling back to in-memory: %s", key, exc)
                # intentionally swallowed — non-critical cache path

        expires_at = time.time() + ttl_seconds
        with cls._memory_lock:
            cls._memory_store[key] = (expires_at, payload)

    @classmethod
    def delete_prefix(cls, prefix: str) -> int:
        removed = 0
        client = cls._client_or_none()
        if client is not None:
            try:
                keys = list(client.scan_iter(f"{prefix}*"))
                if keys:
                    removed += int(client.delete(*keys))
            except Exception as exc:  # noqa: BLE001
                logger.warning("Redis delete_prefix failed for prefix %r, falling back to in-memory: %s", prefix, exc)
                # intentionally swallowed — non-critical cache path

        with cls._memory_lock:
            for key in list(cls._memory_store.keys()):
                if key.startswith(prefix):
                    cls._memory_store.pop(key, None)
                    removed += 1
        return removed

    @classmethod
    def increment(cls, key: str, ttl_seconds: int = 120) -> int:
        ttl_seconds = max(5, int(ttl_seconds))
        client = cls._client_or_none()
        if client is not None:
            try:
                value = int(client.incr(key))
                if value == 1:
                    client.expire(key, ttl_seconds)
                return value
            except Exception as exc:  # noqa: BLE001
                logger.warning("Redis increment failed for key %r, falling back to in-memory: %s", key, exc)
                # intentionally swallowed — non-critical cache path

        now = time.time()
        with cls._memory_lock:
            expires_at, payload = cls._memory_store.get(key, (now + ttl_seconds, "0"))
            if expires_at <= now:
                expires_at = now + ttl_seconds
                current = 0
            else:
                try:
                    current = int(json.loads(payload))
                except Exception:  # noqa: BLE001
                    current = 0
            current += 1
            cls._memory_store[key] = (expires_at, json.dumps(current))
            return current

    @classmethod
    def delete(cls, key: str) -> None:
        client = cls._client_or_none()
        if client is not None:
            try:
                client.delete(key)
                return
            except Exception as exc:  # noqa: BLE001
                logger.warning("Redis delete failed for key %r, falling back to in-memory: %s", key, exc)
                # intentionally swallowed — non-critical cache path

        with cls._memory_lock:
            cls._memory_store.pop(key, None)
