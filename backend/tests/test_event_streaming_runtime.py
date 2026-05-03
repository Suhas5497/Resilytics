from __future__ import annotations

from types import SimpleNamespace

from app.services import monitoring_service as monitoring_module
from app.services.monitoring_service import MonitoringService
from app.services.streaming import event_recalculation_service as recalculation_module
from app.services.streaming import event_worker_service as worker_module
from app.services.streaming.event_stream_service import EventStreamService
from app.services.streaming.stream_metrics_service import StreamMetricsService


def _force_memory_metrics(monkeypatch):
    StreamMetricsService.reset_for_tests()
    monkeypatch.setattr(StreamMetricsService, "_client_or_none", classmethod(lambda cls: None))


def test_event_stream_publish_returns_safe_skip_and_records_metrics(monkeypatch):
    _force_memory_metrics(monkeypatch)
    monkeypatch.setenv("EVENT_STREAM_ENABLED", "false")
    EventStreamService._producer = None
    EventStreamService._init_error = None

    result = EventStreamService.publish_ingestion_event(
        company_id=12,
        source_name="connector",
        event_type="ingestion.connector.received",
        payload={"rows_received": 5},
    )

    telemetry = StreamMetricsService.snapshot()
    assert result["status"] == "skipped"
    assert telemetry["publish_attempts"] == 1
    assert telemetry["publish_skipped"] == 1
    assert telemetry["publish_by_topic"][EventStreamService.TOPICS.ingestion_events] == 1


def test_event_worker_config_respects_enabled_flag(monkeypatch):
    monkeypatch.setenv("EVENT_STREAM_ENABLED", "true")
    enabled = worker_module.EventWorkerConfig.from_env()
    assert enabled.enabled is True

    monkeypatch.setenv("EVENT_STREAM_ENABLED", "false")
    disabled = worker_module.EventWorkerConfig.from_env()
    assert disabled.enabled is False


def test_recompute_request_falls_back_to_async_job_when_publish_skips(monkeypatch):
    _force_memory_metrics(monkeypatch)

    class FakeAsyncJobService:
        def __init__(self, db):
            self.db = db

        def submit_intelligence_recompute(self, **kwargs):
            return {"job_id": "job-123", **kwargs}

    monkeypatch.setattr(
        recalculation_module,
        "AsyncJobService",
        FakeAsyncJobService,
    )
    monkeypatch.setattr(
        recalculation_module.EventStreamService,
        "publish_intelligence_recompute",
        staticmethod(lambda **kwargs: {"status": "skipped", "reason": "disabled"}),
    )

    result = recalculation_module.EventRecalculationService.request_intelligence_recompute(
        db=object(),
        company_id=44,
        reason="connector_ingestion",
        payload={"connector_type": "shopify"},
    )

    assert result["fallback_used"] is True
    assert result["fallback_job"]["job_id"] == "job-123"
    assert result["stream"]["status"] == "skipped"


def test_event_worker_process_message_records_processing_metrics(monkeypatch):
    _force_memory_metrics(monkeypatch)
    config = worker_module.EventWorkerConfig(
        enabled=True,
        brokers=["localhost:9092"],
        group_id="test-group",
        poll_timeout_ms=1000,
        max_retries=3,
        topic_prefix_retry="retry.",
        topic_prefix_dlq="dlq.",
        worker_id="worker-test",
        idle_sleep_seconds=0.1,
    )
    worker = worker_module.EventWorkerService(config=config)
    monkeypatch.setattr(worker, "_dispatch", lambda **kwargs: {"status": "ok", "result": {"job_id": "abc"}})

    result = worker.process_message(
        topic=EventStreamService.TOPICS.simulation_requests,
        envelope={"event_id": "evt-1", "event_type": "simulation.requested", "company_id": 1, "payload": {}},
    )

    telemetry = StreamMetricsService.snapshot()
    assert result["status"] == "ok"
    assert telemetry["consumed_events"] == 1
    assert telemetry["processed_successes"] == 1
    assert telemetry["processing_by_topic"][EventStreamService.TOPICS.simulation_requests] == 1


def test_monitoring_metrics_expose_streaming_status(monkeypatch):
    _force_memory_metrics(monkeypatch)
    StreamMetricsService.record_publish(topic="resilytics.intelligence.recompute", status="published", duration_ms=1.2)

    counts = iter([1, 0, 0, 0, 0, 2, 1, 0, 0])

    class FakeQuery:
        def filter(self, *args, **kwargs):
            return self

        def count(self):
            return next(counts)

    class FakeSession:
        def query(self, model):
            return FakeQuery()

        def close(self):
            return None

    monkeypatch.setattr(monitoring_module, "SessionLocal", lambda: FakeSession())
    monkeypatch.setattr(monitoring_module, "security_controls", SimpleNamespace(snapshot=lambda: {"mode": "test"}))

    metrics = MonitoringService.metrics()

    assert metrics["streaming"]["status"]["telemetry"]["publish_attempts"] == 1
    assert "backlog_proxy" in metrics["streaming"]
