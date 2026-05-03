from __future__ import annotations

from datetime import datetime, timezone
import logging
import os
import threading
from typing import Any, Dict

logger = logging.getLogger(__name__)

try:
    from redis import Redis
except Exception:  # noqa: BLE001
    Redis = None  # type: ignore[assignment]


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


class AssistantMetricsService:
    PREFIX = "resilytics:assistant:metrics"
    _client = None
    _client_attempted = False
    _memory_lock = threading.Lock()
    _memory_counts: Dict[str, float] = {}
    _memory_state: Dict[str, str] = {}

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
    def reset_for_tests(cls) -> None:
        cls._client = None
        cls._client_attempted = False
        with cls._memory_lock:
            cls._memory_counts = {}
            cls._memory_state = {}

    @classmethod
    def _record(cls, *, counters: Dict[str, float] | None = None, state: Dict[str, str] | None = None) -> None:
        counters = counters or {}
        state = state or {}
        now = datetime.now(timezone.utc).isoformat()
        state.setdefault("last_seen_at", now)

        client = cls._client_or_none()
        if client is not None:
            try:
                pipe = client.pipeline()
                if counters:
                    for key, value in counters.items():
                        pipe.hincrbyfloat(f"{cls.PREFIX}:counts", key, float(value))
                if state:
                    pipe.hset(f"{cls.PREFIX}:state", mapping=state)
                pipe.execute()
                return
            except Exception as exc:  # noqa: BLE001
                logger.warning("Redis metrics pipeline write failed, falling back to in-memory: %s", exc)
                # intentionally swallowed — non-critical telemetry path

        with cls._memory_lock:
            for key, value in counters.items():
                cls._memory_counts[key] = cls._memory_counts.get(key, 0.0) + float(value)
            cls._memory_state.update(state)

    @classmethod
    def record_request_start(cls) -> None:
        cls._record(counters={"requests": 1.0})

    @classmethod
    def record_response(
        cls,
        *,
        total_latency_ms: float,
        tool_latency_ms: float = 0.0,
        llm_latency_ms: float = 0.0,
        llm_used: bool,
        fallback_mode: bool,
        async_handoff: bool,
        status: str,
    ) -> None:
        counters: Dict[str, float] = {
            "responses": 1.0,
            "total_latency_ms_total": max(0.0, float(total_latency_ms)),
            "total_latency_samples": 1.0,
            "tool_latency_ms_total": max(0.0, float(tool_latency_ms)),
            "tool_latency_samples": 1.0,
        }
        if llm_used:
            counters["llm_responses"] = 1.0
            counters["llm_latency_ms_total"] = max(0.0, float(llm_latency_ms))
            counters["llm_latency_samples"] = 1.0
        if fallback_mode:
            counters["deterministic_fallbacks"] = 1.0
        if async_handoff:
            counters["async_handoffs"] = 1.0
        counters[f"status_{(status or 'unknown').strip().lower()}"] = 1.0
        cls._record(counters=counters)

    @classmethod
    def record_llm_attempt(cls) -> None:
        cls._record(counters={"llm_attempts": 1.0})

    @classmethod
    def record_llm_failure(cls) -> None:
        cls._record(counters={"llm_failures": 1.0})

    @classmethod
    def record_circuit_open(cls) -> None:
        cls._record(counters={"llm_circuit_open_events": 1.0}, state={"circuit_state": "open"})

    @classmethod
    def record_circuit_closed(cls) -> None:
        cls._record(state={"circuit_state": "closed"})

    @classmethod
    def _read_counts(cls) -> Dict[str, float]:
        client = cls._client_or_none()
        if client is not None:
            try:
                raw = client.hgetall(f"{cls.PREFIX}:counts")
                return {str(k): float(v) for k, v in raw.items()}
            except Exception as exc:  # noqa: BLE001
                logger.warning("Redis metrics counts read failed, falling back to in-memory: %s", exc)
                # intentionally swallowed — non-critical telemetry path
        with cls._memory_lock:
            return dict(cls._memory_counts)

    @classmethod
    def _read_state(cls) -> Dict[str, str]:
        client = cls._client_or_none()
        if client is not None:
            try:
                raw = client.hgetall(f"{cls.PREFIX}:state")
                return {str(k): str(v) for k, v in raw.items()}
            except Exception as exc:  # noqa: BLE001
                logger.warning("Redis metrics state read failed, falling back to in-memory: %s", exc)
                # intentionally swallowed — non-critical telemetry path
        with cls._memory_lock:
            return dict(cls._memory_state)

    @classmethod
    def snapshot(cls) -> Dict[str, Any]:
        counts = cls._read_counts()
        state = cls._read_state()

        def _avg(total_key: str, sample_key: str) -> float:
            samples = max(float(counts.get(sample_key, 0.0)), 0.0)
            if not samples:
                return 0.0
            return round(float(counts.get(total_key, 0.0)) / samples, 3)

        return {
            "llm_configured": _env_bool("LLM_ENABLED", True),
            "requests": int(counts.get("requests", 0.0)),
            "responses": int(counts.get("responses", 0.0)),
            "llm_attempts": int(counts.get("llm_attempts", 0.0)),
            "llm_responses": int(counts.get("llm_responses", 0.0)),
            "llm_failures": int(counts.get("llm_failures", 0.0)),
            "llm_circuit_open_events": int(counts.get("llm_circuit_open_events", 0.0)),
            "deterministic_fallbacks": int(counts.get("deterministic_fallbacks", 0.0)),
            "async_handoffs": int(counts.get("async_handoffs", 0.0)),
            "avg_total_latency_ms": _avg("total_latency_ms_total", "total_latency_samples"),
            "avg_tool_latency_ms": _avg("tool_latency_ms_total", "tool_latency_samples"),
            "avg_llm_latency_ms": _avg("llm_latency_ms_total", "llm_latency_samples"),
            "status_completed": int(counts.get("status_completed", 0.0)),
            "status_blocked": int(counts.get("status_blocked", 0.0)),
            "status_failed": int(counts.get("status_failed", 0.0)),
            "status_queued": int(counts.get("status_queued", 0.0)),
            "last_seen_at": state.get("last_seen_at"),
            "circuit_state": state.get("circuit_state", "closed"),
        }
