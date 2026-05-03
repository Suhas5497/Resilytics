from __future__ import annotations

from datetime import datetime, timezone
import json
import os
import threading
import time
from typing import Any, Dict

try:
    from redis import Redis
except Exception:  # noqa: BLE001
    Redis = None  # type: ignore[assignment]


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


class StreamMetricsService:
    PREFIX = "resilytics:stream:metrics"
    _client = None
    _client_attempted = False
    _memory_lock = threading.Lock()
    _memory_counters: Dict[str, float] = {}
    _memory_topic_publish: Dict[str, float] = {}
    _memory_topic_process: Dict[str, float] = {}
    _memory_state: Dict[str, str] = {}
    _memory_workers: Dict[str, tuple[float, Dict[str, Any]]] = {}

    @classmethod
    def _client_or_none(cls):
        if cls._client_attempted:
            return cls._client
        cls._client_attempted = True
        if Redis is None:
            cls._client = None
            return None
        redis_url = os.getenv("REDIS_URL", "redis://localhost:6380/0").strip()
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
            cls._memory_counters = {}
            cls._memory_topic_publish = {}
            cls._memory_topic_process = {}
            cls._memory_state = {}
            cls._memory_workers = {}

    @classmethod
    def _worker_ttl_seconds(cls) -> int:
        raw = os.getenv("EVENT_WORKER_HEARTBEAT_TTL_SECONDS", "120").strip()
        try:
            return max(30, int(raw))
        except ValueError:
            return 120

    @classmethod
    def _ensure_started_at(cls) -> str:
        now = datetime.now(timezone.utc).isoformat()
        client = cls._client_or_none()
        if client is not None:
            key = f"{cls.PREFIX}:state"
            try:
                client.hsetnx(key, "started_at", now)
                return str(client.hget(key, "started_at") or now)
            except Exception:  # noqa: BLE001
                pass

        with cls._memory_lock:
            existing = cls._memory_state.get("started_at")
            if existing:
                return existing
            cls._memory_state["started_at"] = now
            return now

    @classmethod
    def _record_counter_batch(
        cls,
        *,
        counter_updates: Dict[str, float] | None = None,
        publish_topic: str | None = None,
        process_topic: str | None = None,
        state_updates: Dict[str, str] | None = None,
    ) -> None:
        counter_updates = counter_updates or {}
        state_updates = state_updates or {}
        cls._ensure_started_at()

        client = cls._client_or_none()
        if client is not None:
            try:
                pipe = client.pipeline()
                if counter_updates:
                    counter_key = f"{cls.PREFIX}:counts"
                    for key, value in counter_updates.items():
                        pipe.hincrbyfloat(counter_key, key, float(value))
                if publish_topic:
                    pipe.hincrbyfloat(f"{cls.PREFIX}:topics:publish", publish_topic, 1.0)
                if process_topic:
                    pipe.hincrbyfloat(f"{cls.PREFIX}:topics:process", process_topic, 1.0)
                if state_updates:
                    pipe.hset(f"{cls.PREFIX}:state", mapping=state_updates)
                pipe.execute()
                return
            except Exception:  # noqa: BLE001
                pass

        with cls._memory_lock:
            for key, value in counter_updates.items():
                cls._memory_counters[key] = cls._memory_counters.get(key, 0.0) + float(value)
            if publish_topic:
                cls._memory_topic_publish[publish_topic] = cls._memory_topic_publish.get(publish_topic, 0.0) + 1.0
            if process_topic:
                cls._memory_topic_process[process_topic] = cls._memory_topic_process.get(process_topic, 0.0) + 1.0
            cls._memory_state.update(state_updates)

    @classmethod
    def record_publish(cls, *, topic: str, status: str, duration_ms: float) -> None:
        normalized_status = (status or "unknown").strip().lower()
        now = datetime.now(timezone.utc).isoformat()
        counter_updates: Dict[str, float] = {
            "publish_attempts": 1.0,
            "publish_latency_ms_total": max(0.0, float(duration_ms)),
            "publish_latency_samples": 1.0,
        }
        if normalized_status == "published":
            counter_updates["publish_successes"] = 1.0
        elif normalized_status == "failed":
            counter_updates["publish_failures"] = 1.0
        elif normalized_status == "skipped":
            counter_updates["publish_skipped"] = 1.0
        else:
            counter_updates["publish_unknown"] = 1.0

        state_updates = {
            "last_publish_at": now,
            "last_publish_topic": topic,
        }
        if normalized_status == "published":
            state_updates["last_publish_success_at"] = now

        cls._record_counter_batch(
            counter_updates=counter_updates,
            publish_topic=topic,
            state_updates=state_updates,
        )

    @classmethod
    def record_processing(
        cls,
        *,
        topic: str,
        status: str,
        duration_ms: float,
        retried: bool = False,
        dlq: bool = False,
    ) -> None:
        normalized_status = (status or "unknown").strip().lower()
        now = datetime.now(timezone.utc).isoformat()
        counter_updates: Dict[str, float] = {
            "consumed_events": 1.0,
            "processing_latency_ms_total": max(0.0, float(duration_ms)),
            "processing_latency_samples": 1.0,
        }
        if normalized_status == "ok":
            counter_updates["processed_successes"] = 1.0
        elif normalized_status == "ignored":
            counter_updates["ignored_events"] = 1.0
        else:
            counter_updates["processing_failures"] = 1.0
        if retried:
            counter_updates["retried_events"] = 1.0
        if dlq:
            counter_updates["dlq_events"] = 1.0

        state_updates = {
            "last_processed_at": now,
            "last_processed_topic": topic,
        }
        if normalized_status in {"ok", "ignored"}:
            state_updates["last_successful_processing_at"] = now

        cls._record_counter_batch(
            counter_updates=counter_updates,
            process_topic=topic,
            state_updates=state_updates,
        )

    @classmethod
    def note_worker_startup_failure(cls, *, worker_id: str, error: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        cls._record_counter_batch(
            counter_updates={"worker_startup_failures": 1.0},
            state_updates={
                "last_worker_startup_failure_at": now,
                "last_worker_startup_failure": str(error)[:500],
                "last_worker_startup_failure_id": worker_id,
            },
        )

    @classmethod
    def heartbeat_worker(
        cls,
        *,
        worker_id: str,
        enabled: bool,
        status: str,
        topics: list[str] | None = None,
    ) -> None:
        payload = {
            "worker_id": worker_id,
            "enabled": bool(enabled),
            "status": str(status),
            "topics": list(topics or []),
            "heartbeat_at": datetime.now(timezone.utc).isoformat(),
        }
        ttl_seconds = cls._worker_ttl_seconds()
        client = cls._client_or_none()
        if client is not None:
            try:
                client.setex(f"{cls.PREFIX}:worker:{worker_id}", ttl_seconds, json.dumps(payload, sort_keys=True))
                return
            except Exception:  # noqa: BLE001
                pass

        expires_at = time.time() + ttl_seconds
        with cls._memory_lock:
            cls._memory_workers[worker_id] = (expires_at, payload)

    @classmethod
    def _read_hash(cls, key: str) -> Dict[str, float]:
        client = cls._client_or_none()
        if client is not None:
            try:
                raw = client.hgetall(key)
                return {str(k): float(v) for k, v in raw.items()}
            except Exception:  # noqa: BLE001
                pass

        with cls._memory_lock:
            if key.endswith(":counts"):
                return dict(cls._memory_counters)
            if key.endswith(":topics:publish"):
                return dict(cls._memory_topic_publish)
            if key.endswith(":topics:process"):
                return dict(cls._memory_topic_process)
        return {}

    @classmethod
    def _read_state(cls) -> Dict[str, str]:
        client = cls._client_or_none()
        if client is not None:
            try:
                raw = client.hgetall(f"{cls.PREFIX}:state")
                return {str(k): str(v) for k, v in raw.items()}
            except Exception:  # noqa: BLE001
                pass
        with cls._memory_lock:
            return dict(cls._memory_state)

    @classmethod
    def _read_workers(cls) -> list[Dict[str, Any]]:
        now = time.time()
        client = cls._client_or_none()
        if client is not None:
            try:
                items = []
                for key in client.scan_iter(f"{cls.PREFIX}:worker:*"):
                    payload = client.get(key)
                    if not payload:
                        continue
                    try:
                        decoded = json.loads(payload)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(decoded, dict):
                        items.append(decoded)
                return items
            except Exception:  # noqa: BLE001
                pass

        with cls._memory_lock:
            active: list[Dict[str, Any]] = []
            for worker_id, (expires_at, payload) in list(cls._memory_workers.items()):
                if expires_at <= now:
                    cls._memory_workers.pop(worker_id, None)
                    continue
                active.append(dict(payload))
            return active

    @classmethod
    def snapshot(cls) -> Dict[str, Any]:
        counts = cls._read_hash(f"{cls.PREFIX}:counts")
        publish_by_topic = cls._read_hash(f"{cls.PREFIX}:topics:publish")
        process_by_topic = cls._read_hash(f"{cls.PREFIX}:topics:process")
        state = cls._read_state()
        workers = cls._read_workers()

        started_at_raw = state.get("started_at")
        elapsed_minutes = 0.0
        if started_at_raw:
            try:
                started_at = datetime.fromisoformat(started_at_raw)
                elapsed_minutes = max(
                    0.0001,
                    (datetime.now(timezone.utc) - started_at).total_seconds() / 60.0,
                )
            except ValueError:
                elapsed_minutes = 0.0

        publish_attempts = float(counts.get("publish_attempts", 0.0))
        consumed_events = float(counts.get("consumed_events", 0.0))
        publish_latency_samples = max(float(counts.get("publish_latency_samples", 0.0)), 0.0)
        processing_latency_samples = max(float(counts.get("processing_latency_samples", 0.0)), 0.0)

        return {
            "configured_enabled": _env_bool("EVENT_STREAM_ENABLED", False),
            "publish_attempts": int(publish_attempts),
            "publish_successes": int(counts.get("publish_successes", 0.0)),
            "publish_failures": int(counts.get("publish_failures", 0.0)),
            "publish_skipped": int(counts.get("publish_skipped", 0.0)),
            "consumed_events": int(consumed_events),
            "processed_successes": int(counts.get("processed_successes", 0.0)),
            "processing_failures": int(counts.get("processing_failures", 0.0)),
            "ignored_events": int(counts.get("ignored_events", 0.0)),
            "retried_events": int(counts.get("retried_events", 0.0)),
            "dlq_events": int(counts.get("dlq_events", 0.0)),
            "worker_startup_failures": int(counts.get("worker_startup_failures", 0.0)),
            "publish_rate_per_minute": round(publish_attempts / elapsed_minutes, 2) if elapsed_minutes else 0.0,
            "processing_rate_per_minute": round(consumed_events / elapsed_minutes, 2) if elapsed_minutes else 0.0,
            "avg_publish_latency_ms": round(
                float(counts.get("publish_latency_ms_total", 0.0)) / publish_latency_samples,
                3,
            ) if publish_latency_samples else 0.0,
            "avg_processing_latency_ms": round(
                float(counts.get("processing_latency_ms_total", 0.0)) / processing_latency_samples,
                3,
            ) if processing_latency_samples else 0.0,
            "publish_by_topic": {key: int(value) for key, value in publish_by_topic.items()},
            "processing_by_topic": {key: int(value) for key, value in process_by_topic.items()},
            "last_publish_at": state.get("last_publish_at"),
            "last_publish_success_at": state.get("last_publish_success_at"),
            "last_processed_at": state.get("last_processed_at"),
            "last_successful_processing_at": state.get("last_successful_processing_at"),
            "active_workers": workers,
            "active_worker_count": len(workers),
            "backlog_proxy": {
                "retry_events": int(counts.get("retried_events", 0.0)),
                "dlq_events": int(counts.get("dlq_events", 0.0)),
            },
        }
