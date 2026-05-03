from __future__ import annotations

import os
import sys

from app.services.queue import QUEUE_NAMES, run_worker


def main(argv: list[str] | None = None) -> int:
    args = list(argv or sys.argv[1:])
    queue_names = args or [QUEUE_NAMES.simulations, QUEUE_NAMES.ingestion, QUEUE_NAMES.analytics]
    worker_name = os.getenv("RQ_WORKER_NAME")
    burst = os.getenv("RQ_WORKER_BURST", "false").strip().lower() in {"1", "true", "yes", "on"}
    run_worker(queue_names=queue_names, worker_name=worker_name, burst=burst)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
