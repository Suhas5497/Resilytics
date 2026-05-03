from __future__ import annotations

from dataclasses import dataclass
import json
import logging
import os
import time
from typing import Any, Dict, Iterable, List

try:
    from kafka import KafkaConsumer
except ModuleNotFoundError:  # pragma: no cover - optional dependency
    KafkaConsumer = None  # type: ignore[assignment]

from app.database import SessionLocal
from app.models.fact_stream_dlq import FactStreamDlq
from app.services.async_job_service import AsyncJobService
from app.services.intelligence.composite_intelligence_service import CompositeIntelligenceService
from app.services.learning.decision_memory_service import DecisionMemoryService
from app.services.platform.mart_refresh_service import MartRefreshService
from app.services.streaming.event_contracts import parse_envelope
from app.services.streaming.event_recalculation_service import EventRecalculationService
from app.services.streaming.event_stream_service import EventStreamService
from app.services.streaming.stream_metrics_service import StreamMetricsService


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


@dataclass(frozen=True)
class EventWorkerConfig:
    enabled: bool
    brokers: List[str]
    group_id: str
    poll_timeout_ms: int
    max_retries: int
    topic_prefix_retry: str
    topic_prefix_dlq: str
    worker_id: str
    idle_sleep_seconds: float

    @classmethod
    def from_env(cls) -> "EventWorkerConfig":
        brokers = [
            broker.strip()
            for broker in os.getenv("EVENT_STREAM_BROKERS", "redpanda:9092").split(",")
            if broker.strip()
        ]
        return cls(
            enabled=_env_bool("EVENT_STREAM_ENABLED", False),
            brokers=brokers,
            group_id=os.getenv("EVENT_CONSUMER_GROUP_ID", "resilytics-intelligence-workers"),
            poll_timeout_ms=max(200, _env_int("EVENT_CONSUMER_POLL_TIMEOUT_MS", 1200)),
            max_retries=max(0, _env_int("EVENT_STREAM_MAX_RETRIES", 3)),
            topic_prefix_retry=os.getenv("EVENT_STREAM_RETRY_PREFIX", "retry."),
            topic_prefix_dlq=os.getenv("EVENT_STREAM_DLQ_PREFIX", "dlq."),
            worker_id=os.getenv("EVENT_WORKER_ID", f"stream-worker-{os.getpid()}"),
            idle_sleep_seconds=float(os.getenv("EVENT_WORKER_IDLE_SLEEP_SECONDS", "0.4")),
        )


class EventWorkerService:
    """
    Stream consumer for real-time intelligence recalculation.
    Handles retry + DLQ with deterministic tenant-keyed envelopes.
    """

    def __init__(self, config: EventWorkerConfig | None = None):
        self.config = config or EventWorkerConfig.from_env()
        self._running = True
        self._consumer = None
        self._logger = logging.getLogger("resilytics.stream_worker")

    def stop(self) -> None:
        self._running = False

    def _base_topics(self) -> List[str]:
        topics = [
            EventStreamService.TOPICS.ingestion_events,
            EventStreamService.TOPICS.data_refresh,
            EventStreamService.TOPICS.simulation_requests,
            EventStreamService.TOPICS.decision_evaluations,
            EventStreamService.TOPICS.intelligence_recompute,
        ]
        retry_topics = [f"{self.config.topic_prefix_retry}{name}" for name in topics]
        return topics + retry_topics

    def _build_consumer(self):
        if not self.config.enabled:
            raise RuntimeError("Event stream worker is disabled (EVENT_STREAM_ENABLED=false).")
        if KafkaConsumer is None:
            StreamMetricsService.note_worker_startup_failure(
                worker_id=self.config.worker_id,
                error="kafka-python package is not installed.",
            )
            raise RuntimeError("kafka-python package is not installed.")
        if not self.config.brokers:
            StreamMetricsService.note_worker_startup_failure(
                worker_id=self.config.worker_id,
                error="EVENT_STREAM_BROKERS is empty.",
            )
            raise RuntimeError("EVENT_STREAM_BROKERS is empty.")
        try:
            return KafkaConsumer(
                *self._base_topics(),
                bootstrap_servers=self.config.brokers,
                group_id=self.config.group_id,
                enable_auto_commit=False,
                auto_offset_reset=os.getenv("EVENT_CONSUMER_AUTO_OFFSET_RESET", "latest"),
                value_deserializer=lambda value: json.loads(value.decode("utf-8")),
                consumer_timeout_ms=1000,
            )
        except Exception as exc:  # noqa: BLE001
            StreamMetricsService.note_worker_startup_failure(
                worker_id=self.config.worker_id,
                error=str(exc),
            )
            raise

    @staticmethod
    def _topic_base_name(topic: str, retry_prefix: str) -> str:
        if topic.startswith(retry_prefix):
            return topic[len(retry_prefix) :]
        return topic

    def _write_dlq(
        self,
        *,
        topic: str,
        envelope: Dict[str, Any],
        error_message: str,
        retry_count: int,
    ) -> None:
        db = SessionLocal()
        try:
            db.add(
                FactStreamDlq(
                    company_id=_safe_int(envelope.get("company_id"), 0) or None,
                    topic=topic,
                    event_id=str(envelope.get("event_id") or ""),
                    event_type=str(envelope.get("event_type") or "unknown"),
                    payload_json=json.dumps(envelope, sort_keys=True),
                    error_message=error_message,
                    retry_count=retry_count,
                    source_service=str((envelope.get("metadata") or {}).get("source_service") or ""),
                )
            )
            db.commit()
        finally:
            db.close()

    def _schedule_retry_or_dlq(self, *, topic: str, envelope: Dict[str, Any], error_message: str) -> Dict[str, Any]:
        metadata = envelope.get("metadata") or {}
        attempt = _safe_int(metadata.get("attempt"), 0)
        max_retries = _safe_int(metadata.get("max_retries"), self.config.max_retries)
        if attempt < max_retries:
            metadata["attempt"] = attempt + 1
            envelope["metadata"] = metadata
            retry_topic = f"{self.config.topic_prefix_retry}{self._topic_base_name(topic, self.config.topic_prefix_retry)}"
            publish_result = EventStreamService.publish_raw(
                topic=retry_topic,
                company_id=_safe_int(envelope.get("company_id"), 0),
                envelope=envelope,
            )
            return {
                "status": "retry_scheduled",
                "publish": publish_result,
            }

        self._write_dlq(
            topic=topic,
            envelope=envelope,
            error_message=error_message,
            retry_count=attempt,
        )
        dlq_topic = f"{self.config.topic_prefix_dlq}{self._topic_base_name(topic, self.config.topic_prefix_retry)}"
        dlq_result = EventStreamService.publish_raw(
            topic=dlq_topic,
            company_id=_safe_int(envelope.get("company_id"), 0),
            envelope=envelope,
        )
        return {"status": "dlq", "dlq_publish": dlq_result}

    def _dispatch_recompute(self, *, company_id: int, reason: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        db = SessionLocal()
        try:
            intelligence = CompositeIntelligenceService(db).compute(
                company_id=company_id,
                persist=True,
            )
            marts = MartRefreshService(db).refresh(
                concurrent=False,
                company_id=company_id,
            )
            update = EventStreamService.publish_analytics_update(
                company_id=company_id,
                update_type="analytics.intelligence.recomputed",
                payload={
                    "reason": reason,
                    "payload": payload,
                    "snapshot_date": intelligence.get("snapshot_date"),
                    "composite_intelligence_score": (intelligence.get("metrics") or {}).get(
                        "composite_intelligence_score"
                    ),
                },
            )
            return {
                "intelligence_snapshot_id": intelligence.get("persisted_snapshot_id"),
                "mart_refresh_ok": bool(marts.get("ok")),
                "analytics_update": update,
            }
        finally:
            db.close()

    def _handle_data_refresh(self, *, company_id: int, payload: Dict[str, Any]) -> Dict[str, Any]:
        db = SessionLocal()
        try:
            dataset = str(payload.get("dataset") or "sales_batches")
            source_type = str(payload.get("source_type") or "stream")
            include_ingestion = bool(payload.get("include_ingestion", False))
            return AsyncJobService(db).submit_warehouse_pipeline(
                company_id=company_id,
                dataset=dataset,
                source_type=source_type,
                include_ingestion=include_ingestion,
                submitted_by="event-stream:data_refresh",
            )
        finally:
            db.close()

    def _handle_decision_evaluation(self, *, company_id: int, payload: Dict[str, Any]) -> Dict[str, Any]:
        memory_id = str(payload.get("memory_id") or "").strip()
        if not memory_id:
            raise ValueError("decision.evaluation payload requires memory_id.")

        actual_revenue_delta_pct = float(payload.get("actual_revenue_delta_pct") or 0.0)
        actual_margin_delta_bps = float(payload.get("actual_margin_delta_bps") or 0.0)
        actual_risk_delta = payload.get("actual_risk_delta") or {}

        db = SessionLocal()
        try:
            outcome = DecisionMemoryService(db).update_outcome(
                company_id=company_id,
                memory_id=memory_id,
                actual_revenue_delta_pct=actual_revenue_delta_pct,
                actual_margin_delta_bps=actual_margin_delta_bps,
                actual_risk_delta=actual_risk_delta,
                status=str(payload.get("status") or "realized"),
            )
        finally:
            db.close()

        db = SessionLocal()
        try:
            recompute = EventRecalculationService.request_intelligence_recompute(
                db=db,
                company_id=company_id,
                reason="decision_evaluation",
                payload={"memory_id": memory_id},
                submitted_by="event-stream:decision_evaluation:fallback",
            )
        finally:
            db.close()
        return {"outcome": outcome, "recompute_event": recompute}

    def _handle_simulation_request(self, *, company_id: int, payload: Dict[str, Any]) -> Dict[str, Any]:
        assumptions = payload.get("assumptions") or {}
        shock_input = assumptions.get("shock_input") if isinstance(assumptions, dict) else None
        db = SessionLocal()
        try:
            service = AsyncJobService(db)
            if shock_input or payload.get("shock_type"):
                return service.submit_shock_simulation(
                    company_id=company_id,
                    user_id=None,
                    question=payload.get("question"),
                    shock_type=(shock_input or {}).get("shock_type") or payload.get("shock_type"),
                    percentage_change=(shock_input or {}).get("percentage_change") or payload.get("percentage_change"),
                    affected_product=(shock_input or {}).get("affected_product") or payload.get("affected_product"),
                    affected_customer=(shock_input or {}).get("affected_customer") or payload.get("affected_customer"),
                    time_horizon_days=_safe_int((shock_input or {}).get("time_horizon_days"), 90),
                    confidence_assumption=float((shock_input or {}).get("confidence_assumption") or 0.72),
                    downside_threshold_pct=float((shock_input or {}).get("downside_threshold_pct") or 15.0),
                    assumptions=assumptions if isinstance(assumptions, dict) else {},
                    iterations=_safe_int(payload.get("iterations"), 10000),
                    submitted_by="event-stream:simulation",
                )
            return service.submit_scenario_run(
                company_id=company_id,
                user_id=None,
                question=str(payload.get("question") or ""),
                assumptions=assumptions if isinstance(assumptions, dict) else {},
                iterations=_safe_int(payload.get("iterations"), 10000),
                lambda_risk=float(payload.get("lambda_risk") or 0.6),
                submitted_by="event-stream:simulation",
            )
        finally:
            db.close()

    def _dispatch(self, *, topic: str, envelope: Dict[str, Any]) -> Dict[str, Any]:
        parsed = parse_envelope(envelope)
        company_id = int(parsed.company_id)
        payload = parsed.payload or {}
        base_topic = self._topic_base_name(topic, self.config.topic_prefix_retry)

        if base_topic == EventStreamService.TOPICS.ingestion_events:
            db = SessionLocal()
            try:
                refresh_request = EventRecalculationService.request_data_refresh(
                    db=db,
                    company_id=company_id,
                    trigger="ingestion_event",
                    payload={
                        "source_name": payload.get("source_name"),
                        "source_type": str((payload.get("event_payload") or {}).get("source_type") or "stream"),
                        "dataset": str((payload.get("event_payload") or {}).get("dataset") or "sales_batches"),
                        "include_ingestion": False,
                    },
                    submitted_by="event-stream:ingestion_event:fallback",
                )
            finally:
                db.close()
            return {"status": "ok", "data_refresh_event": refresh_request}

        if base_topic == EventStreamService.TOPICS.data_refresh:
            job = self._handle_data_refresh(company_id=company_id, payload=payload)
            return {"status": "ok", "job": job}

        if base_topic == EventStreamService.TOPICS.intelligence_recompute:
            db = SessionLocal()
            try:
                result = AsyncJobService(db).submit_intelligence_recompute(
                    company_id=company_id,
                    reason=str(payload.get("reason") or "stream"),
                    payload=payload,
                    submitted_by="event-stream:intelligence",
                )
            finally:
                db.close()
            return {"status": "ok", "result": result}

        if base_topic == EventStreamService.TOPICS.decision_evaluations:
            result = self._handle_decision_evaluation(company_id=company_id, payload=payload)
            return {"status": "ok", "result": result}

        if base_topic == EventStreamService.TOPICS.simulation_requests:
            result = self._handle_simulation_request(company_id=company_id, payload=payload)
            return {"status": "ok", "result": result}

        return {"status": "ignored", "reason": f"No handler for topic={base_topic}"}

    def process_message(self, *, topic: str, envelope: Dict[str, Any]) -> Dict[str, Any]:
        started = time.perf_counter()
        try:
            result = self._dispatch(topic=topic, envelope=envelope)
            StreamMetricsService.record_processing(
                topic=topic,
                status=str(result.get("status") or "ok"),
                duration_ms=(time.perf_counter() - started) * 1000.0,
            )
            return result
        except Exception as exc:  # noqa: BLE001
            normalized = envelope if isinstance(envelope, dict) else {"payload": envelope}
            if "event_id" not in normalized:
                normalized["event_id"] = "unknown"
            if "event_type" not in normalized:
                normalized["event_type"] = "unknown"
            if "company_id" not in normalized:
                normalized["company_id"] = 0
            if "metadata" not in normalized or not isinstance(normalized.get("metadata"), dict):
                normalized["metadata"] = {"attempt": 0, "max_retries": self.config.max_retries}
            retry = self._schedule_retry_or_dlq(
                topic=topic,
                envelope=normalized,
                error_message=str(exc),
            )
            retry_status = str(retry.get("status") or "").strip().lower()
            StreamMetricsService.record_processing(
                topic=topic,
                status="failed",
                duration_ms=(time.perf_counter() - started) * 1000.0,
                retried=retry_status == "retry_scheduled",
                dlq=retry_status == "dlq",
            )
            return {"status": "failed", "error": str(exc), "retry": retry}

    def run_forever(self) -> None:
        if not self.config.enabled:
            self._logger.info("event_stream_worker_disabled worker_id=%s", self.config.worker_id)
            try:
                while self._running:
                    StreamMetricsService.heartbeat_worker(
                        worker_id=self.config.worker_id,
                        enabled=False,
                        status="disabled",
                        topics=self._base_topics(),
                    )
                    time.sleep(max(1.0, self.config.idle_sleep_seconds))
            finally:
                StreamMetricsService.heartbeat_worker(
                    worker_id=self.config.worker_id,
                    enabled=False,
                    status="stopped",
                    topics=self._base_topics(),
                )
            return

        consumer = self._build_consumer()
        self._consumer = consumer
        self._logger.info(
            "event_stream_worker_started worker_id=%s group_id=%s topics=%s",
            self.config.worker_id,
            self.config.group_id,
            ",".join(self._base_topics()),
        )
        try:
            while self._running:
                StreamMetricsService.heartbeat_worker(
                    worker_id=self.config.worker_id,
                    enabled=True,
                    status="running",
                    topics=self._base_topics(),
                )
                records = consumer.poll(timeout_ms=self.config.poll_timeout_ms)
                if not records:
                    time.sleep(max(0.05, self.config.idle_sleep_seconds))
                    continue

                for _tp, messages in records.items():
                    for message in messages:
                        envelope = message.value
                        result = self.process_message(topic=message.topic, envelope=envelope)
                        if result.get("status") == "failed":
                            self._logger.warning(
                                "event_stream_message_failed topic=%s partition=%s offset=%s error=%s",
                                message.topic,
                                message.partition,
                                message.offset,
                                result.get("error"),
                            )
                        consumer.commit()
        finally:
            try:
                consumer.close(timeout=5)
            except Exception:  # noqa: BLE001
                pass
            self._consumer = None
            StreamMetricsService.heartbeat_worker(
                worker_id=self.config.worker_id,
                enabled=True,
                status="stopped",
                topics=self._base_topics(),
            )
            self._logger.info("event_stream_worker_stopped worker_id=%s", self.config.worker_id)
