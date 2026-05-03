from __future__ import annotations

import os
import signal

from app.services.queue import QUEUE_NAMES, run_worker


RUNNING = True


def _handle_stop(signum, frame) -> None:  # noqa: ANN001, D401
    global RUNNING
    RUNNING = False


def _queue_names() -> list[str]:
    raw = os.getenv("RQ_QUEUES", "")
    names = [item.strip() for item in raw.split(",") if item.strip()]
    if names:
        return names
    return [QUEUE_NAMES.simulations, QUEUE_NAMES.ingestion, QUEUE_NAMES.analytics]


def main() -> None:
    signal.signal(signal.SIGTERM, _handle_stop)
    signal.signal(signal.SIGINT, _handle_stop)

    worker_id = os.getenv("QUEUE_WORKER_ID") or f"rq-worker-{os.getpid()}"
    queues = _queue_names()

    print(
        f"[queue-worker] starting worker_id={worker_id} "
        f"queues={','.join(queues)}"
    )
    run_worker(queue_names=queues, worker_name=worker_id, burst=False)
    print("[queue-worker] stopped")


if __name__ == "__main__":
    main()
