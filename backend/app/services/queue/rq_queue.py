from __future__ import annotations

from dataclasses import dataclass
import os
import signal
from typing import Any, Iterable

from redis import Redis
from rq import Connection, Queue, Retry, SimpleWorker, Worker
from rq.timeouts import TimerDeathPenalty, UnixSignalDeathPenalty


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


@dataclass(frozen=True)
class QueueNames:
    simulations: str = "simulations"
    ingestion: str = "ingestion"
    analytics: str = "analytics"


QUEUE_NAMES = QueueNames()


@dataclass(frozen=True)
class QueueDefaults:
    timeout_seconds: int
    retry_max: int
    retry_intervals: tuple[int, ...]
    result_ttl_seconds: int
    failure_ttl_seconds: int


_REDIS_CLIENT: Redis | None = None


def get_redis_connection() -> Redis:
    global _REDIS_CLIENT
    if _REDIS_CLIENT is not None:
        return _REDIS_CLIENT
    redis_url = os.getenv("REDIS_URL", "").strip()
    if not redis_url:
        raise RuntimeError("Missing REDIS_URL for async job queue.")
    client = Redis.from_url(redis_url)
    client.ping()
    _REDIS_CLIENT = client
    return client


def _queue_defaults(queue_name: str) -> QueueDefaults:
    key = queue_name.strip().lower()
    prefix = {
        QUEUE_NAMES.simulations: "SIMULATION",
        QUEUE_NAMES.ingestion: "INGESTION",
        QUEUE_NAMES.analytics: "ANALYTICS",
    }.get(key, "ASYNC")
    timeout = max(30, _env_int(f"RQ_{prefix}_TIMEOUT_SECONDS", _env_int("RQ_DEFAULT_TIMEOUT_SECONDS", 1800)))
    retry_max = max(0, _env_int(f"RQ_{prefix}_RETRY_MAX", _env_int("RQ_DEFAULT_RETRY_MAX", 2)))
    retry_raw = os.getenv(f"RQ_{prefix}_RETRY_INTERVALS", os.getenv("RQ_DEFAULT_RETRY_INTERVALS", "10,30,90"))
    retry_intervals = tuple(
        max(1, int(item.strip()))
        for item in retry_raw.split(",")
        if item.strip().isdigit()
    )
    return QueueDefaults(
        timeout_seconds=timeout,
        retry_max=retry_max,
        retry_intervals=retry_intervals or (10, 30, 90),
        result_ttl_seconds=max(60, _env_int("RQ_RESULT_TTL_SECONDS", 86400)),
        failure_ttl_seconds=max(300, _env_int("RQ_FAILURE_TTL_SECONDS", 604800)),
    )


def get_queue(queue_name: str) -> Queue:
    defaults = _queue_defaults(queue_name)
    return Queue(
        name=queue_name,
        connection=get_redis_connection(),
        default_timeout=defaults.timeout_seconds,
    )


def _worker_class() -> type[Worker]:
    override = os.getenv("RQ_WORKER_CLASS", "").strip().lower()
    if override == "simple":
        return SimpleWorker
    if override in {"standard", "worker"}:
        return Worker
    if not hasattr(os, "fork"):
        return SimpleWorker
    return Worker


def _death_penalty_class():
    override = os.getenv("RQ_DEATH_PENALTY_CLASS", "").strip().lower()
    if override == "timer":
        return TimerDeathPenalty
    if override in {"signal", "unix"}:
        return UnixSignalDeathPenalty
    if not hasattr(signal, "SIGALRM"):
        return TimerDeathPenalty
    return UnixSignalDeathPenalty


def enqueue_job(
    *,
    queue_name: str,
    job_id: str,
    function_path: str,
    kwargs: dict[str, Any],
) -> dict[str, Any]:
    queue = get_queue(queue_name)
    defaults = _queue_defaults(queue_name)
    retry = Retry(max=defaults.retry_max, interval=list(defaults.retry_intervals)) if defaults.retry_max > 0 else None
    job = queue.enqueue_call(
        func=function_path,
        kwargs=kwargs,
        job_id=job_id,
        timeout=defaults.timeout_seconds,
        retry=retry,
        result_ttl=defaults.result_ttl_seconds,
        failure_ttl=defaults.failure_ttl_seconds,
        description=f"{queue_name}:{job_id}",
    )
    return {
        "job_id": job.id,
        "queue_name": queue.name,
        "status": job.get_status(refresh=False),
    }


def run_worker(
    *,
    queue_names: Iterable[str],
    worker_name: str | None = None,
    burst: bool = False,
) -> None:
    queues = [get_queue(name) for name in queue_names]
    if not queues:
        raise RuntimeError("At least one queue is required to start an RQ worker.")
    with Connection(get_redis_connection()):
        worker = _worker_class()(queues, name=worker_name)
        worker.death_penalty_class = _death_penalty_class()
        worker.work(burst=burst)
