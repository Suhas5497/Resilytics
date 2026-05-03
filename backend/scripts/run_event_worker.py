from __future__ import annotations

import signal
import time

from app.services.streaming.event_worker_service import EventWorkerService
from app.services.streaming.stream_metrics_service import StreamMetricsService


def main() -> None:
    worker = EventWorkerService()
    signal.signal(signal.SIGTERM, lambda signum, frame: worker.stop())  # noqa: ARG005
    signal.signal(signal.SIGINT, lambda signum, frame: worker.stop())  # noqa: ARG005
    if not worker.config.enabled:
        print(f"[event-worker] disabled worker_id={worker.config.worker_id}; idling")
        try:
            while worker._running:  # noqa: SLF001
                StreamMetricsService.heartbeat_worker(
                    worker_id=worker.config.worker_id,
                    enabled=False,
                    status="disabled",
                    topics=worker._base_topics(),  # noqa: SLF001
                )
                time.sleep(max(1.0, worker.config.idle_sleep_seconds))
        except KeyboardInterrupt:
            return
    try:
        worker.run_forever()
    except Exception as exc:  # noqa: BLE001
        print(f"[event-worker] fatal error: {exc}")
        raise


if __name__ == "__main__":
    main()
