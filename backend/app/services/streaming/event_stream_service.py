from __future__ import annotations

from dataclasses import dataclass
import json
import os
import threading
import time
from typing import Any, Dict, Optional

try:
    from kafka import KafkaProducer
except ModuleNotFoundError:  # pragma: no cover - optional dependency in some envs
    KafkaProducer = None  # type: ignore[assignment]

from app.services.streaming.event_contracts import build_envelope
from app.services.streaming.stream_metrics_service import StreamMetricsService


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class StreamTopics:
    ingestion_events: str
    data_refresh: str
    simulation_requests: str
    decision_evaluations: str
    intelligence_recompute: str
    analytics_updates: str


class EventStreamService:
    """
    Kafka/Redpanda producer facade for operational events.
    Safe fallback: if disabled or broker unavailable, returns status and never raises.
    """

    _lock = threading.Lock()
    _producer: Optional[KafkaProducer] = None
    _init_error: Optional[str] = None

    TOPICS = StreamTopics(
        ingestion_events=os.getenv("STREAM_TOPIC_INGESTION", "resilytics.ingestion.events"),
        data_refresh=os.getenv("STREAM_TOPIC_DATA_REFRESH", "resilytics.data.refresh"),
        simulation_requests=os.getenv("STREAM_TOPIC_SIMULATION", "resilytics.simulation.requests"),
        decision_evaluations=os.getenv("STREAM_TOPIC_DECISION_EVAL", "resilytics.decision.evaluations"),
        intelligence_recompute=os.getenv(
            "STREAM_TOPIC_INTELLIGENCE_RECOMPUTE",
            "resilytics.intelligence.recompute",
        ),
        analytics_updates=os.getenv("STREAM_TOPIC_ANALYTICS", "resilytics.analytics.updates"),
    )

    @classmethod
    def enabled(cls) -> bool:
        return _env_bool("EVENT_STREAM_ENABLED", default=False) and KafkaProducer is not None

    @classmethod
    def _build_producer(cls) -> Optional[KafkaProducer]:
        if not cls.enabled():
            return None
        if KafkaProducer is None:
            cls._init_error = "kafka-python package is not installed."
            return None

        brokers = [
            broker.strip()
            for broker in os.getenv("EVENT_STREAM_BROKERS", "redpanda:9092").split(",")
            if broker.strip()
        ]
        if not brokers:
            cls._init_error = "EVENT_STREAM_BROKERS is empty."
            return None

        timeout_ms = int(os.getenv("EVENT_STREAM_REQUEST_TIMEOUT_MS", "4000"))
        retries = int(os.getenv("EVENT_STREAM_RETRIES", "3"))
        client_id = os.getenv("EVENT_STREAM_CLIENT_ID", "resilytics-api")

        return KafkaProducer(
            bootstrap_servers=brokers,
            value_serializer=lambda value: json.dumps(value, separators=(",", ":"), sort_keys=True).encode("utf-8"),
            key_serializer=lambda key: str(key).encode("utf-8"),
            acks="all",
            retries=max(0, retries),
            request_timeout_ms=max(1000, timeout_ms),
            client_id=client_id,
        )

    @classmethod
    def _get_producer(cls) -> Optional[KafkaProducer]:
        if cls._producer is not None:
            return cls._producer
        with cls._lock:
            if cls._producer is not None:
                return cls._producer
            try:
                cls._producer = cls._build_producer()
            except Exception as exc:  # noqa: BLE001
                cls._producer = None
                cls._init_error = str(exc)
            return cls._producer

    @classmethod
    def _publish(
        cls,
        *,
        topic: str,
        company_id: int,
        event_type: str,
        payload: Dict[str, Any],
        trace_id: str | None = None,
        source_service: str = "resilytics-api",
    ) -> Dict[str, Any]:
        envelope = build_envelope(
            event_type=event_type,
            company_id=company_id,
            payload=payload,
            trace_id=trace_id,
            source_service=source_service,
            max_retries=int(os.getenv("EVENT_STREAM_MAX_RETRIES", "3")),
        )
        return cls.publish_raw(
            topic=topic,
            company_id=company_id,
            envelope=envelope,
        )

    @classmethod
    def publish_raw(cls, *, topic: str, company_id: int, envelope: Dict[str, Any]) -> Dict[str, Any]:
        event_id = str(envelope.get("event_id") or "")
        started = time.perf_counter()
        producer = cls._get_producer()
        if producer is None:
            result = {
                "status": "skipped",
                "topic": topic,
                "event_id": event_id,
                "reason": cls._init_error or "event streaming disabled",
            }
            StreamMetricsService.record_publish(
                topic=topic,
                status=str(result.get("status") or "skipped"),
                duration_ms=(time.perf_counter() - started) * 1000.0,
            )
            return result

        timeout_seconds = float(os.getenv("EVENT_STREAM_DELIVERY_TIMEOUT_SECONDS", "5"))
        try:
            future = producer.send(topic, key=f"company:{company_id}", value=envelope)
            record = future.get(timeout=max(0.5, timeout_seconds))
            result = {
                "status": "published",
                "topic": topic,
                "event_id": event_id,
                "partition": int(record.partition),
                "offset": int(record.offset),
            }
            StreamMetricsService.record_publish(
                topic=topic,
                status="published",
                duration_ms=(time.perf_counter() - started) * 1000.0,
            )
            return result
        except Exception as exc:  # noqa: BLE001
            cls._init_error = str(exc)
            result = {
                "status": "failed",
                "topic": topic,
                "event_id": event_id,
                "error": str(exc),
            }
            StreamMetricsService.record_publish(
                topic=topic,
                status="failed",
                duration_ms=(time.perf_counter() - started) * 1000.0,
            )
            return result

    @staticmethod
    def requires_fallback(result: Dict[str, Any] | None) -> bool:
        if not isinstance(result, dict):
            return True
        return str(result.get("status") or "").strip().lower() != "published"

    @classmethod
    def publish_ingestion_event(
        cls,
        *,
        company_id: int,
        source_name: str,
        event_type: str,
        payload: Dict[str, Any],
    ) -> Dict[str, Any]:
        return cls._publish(
            topic=cls.TOPICS.ingestion_events,
            company_id=company_id,
            event_type=event_type,
            payload={
                "source_name": source_name,
                "event_payload": payload,
            },
        )

    @classmethod
    def publish_data_refresh(
        cls,
        *,
        company_id: int,
        trigger: str,
        payload: Dict[str, Any],
    ) -> Dict[str, Any]:
        return cls._publish(
            topic=cls.TOPICS.data_refresh,
            company_id=company_id,
            event_type="data.refresh.requested",
            payload={
                "trigger": trigger,
                **(payload or {}),
            },
        )

    @classmethod
    def publish_simulation_request(
        cls,
        *,
        company_id: int,
        scenario_run_id: str,
        question: str,
        assumptions: Dict[str, Any],
        iterations: int,
    ) -> Dict[str, Any]:
        return cls._publish(
            topic=cls.TOPICS.simulation_requests,
            company_id=company_id,
            event_type="simulation.requested",
            payload={
                "scenario_run_id": scenario_run_id,
                "question": question,
                "assumptions": assumptions,
                "iterations": int(iterations),
            },
        )

    @classmethod
    def publish_simulation_trigger(
        cls,
        *,
        company_id: int,
        scenario_run_id: str,
        question: str,
        assumptions: Dict[str, Any],
        iterations: int,
    ) -> Dict[str, Any]:
        # Backward-compatible alias.
        return cls.publish_simulation_request(
            company_id=company_id,
            scenario_run_id=scenario_run_id,
            question=question,
            assumptions=assumptions,
            iterations=iterations,
        )

    @classmethod
    def publish_decision_evaluation(
        cls,
        *,
        company_id: int,
        decision_id: str,
        strategy_name: str,
        payload: Dict[str, Any],
    ) -> Dict[str, Any]:
        return cls._publish(
            topic=cls.TOPICS.decision_evaluations,
            company_id=company_id,
            event_type="decision.evaluation.recorded",
            payload={
                "decision_id": decision_id,
                "strategy_name": strategy_name,
                **(payload or {}),
            },
        )

    @classmethod
    def publish_intelligence_recompute(
        cls,
        *,
        company_id: int,
        reason: str,
        payload: Dict[str, Any] | None = None,
    ) -> Dict[str, Any]:
        return cls._publish(
            topic=cls.TOPICS.intelligence_recompute,
            company_id=company_id,
            event_type="intelligence.recompute.requested",
            payload={
                "reason": reason,
                **(payload or {}),
            },
        )

    @classmethod
    def publish_analytics_update(
        cls,
        *,
        company_id: int,
        update_type: str,
        payload: Dict[str, Any],
    ) -> Dict[str, Any]:
        return cls._publish(
            topic=cls.TOPICS.analytics_updates,
            company_id=company_id,
            event_type=update_type,
            payload=payload,
        )

    @classmethod
    def status(cls) -> Dict[str, Any]:
        telemetry = StreamMetricsService.snapshot()
        return {
            "enabled": cls.enabled(),
            "kafka_installed": KafkaProducer is not None,
            "brokers": [
                broker.strip()
                for broker in os.getenv("EVENT_STREAM_BROKERS", "redpanda:9092").split(",")
                if broker.strip()
            ],
            "topics": {
                "ingestion_events": cls.TOPICS.ingestion_events,
                "data_refresh": cls.TOPICS.data_refresh,
                "simulation_requests": cls.TOPICS.simulation_requests,
                "simulation_triggers": cls.TOPICS.simulation_requests,
                "decision_evaluations": cls.TOPICS.decision_evaluations,
                "intelligence_recompute": cls.TOPICS.intelligence_recompute,
                "analytics_updates": cls.TOPICS.analytics_updates,
            },
            "last_init_error": cls._init_error,
            "telemetry": telemetry,
        }

    @classmethod
    def close(cls) -> None:
        with cls._lock:
            if cls._producer is None:
                return
            try:
                cls._producer.flush(timeout=3.0)
                cls._producer.close(timeout=3.0)
            except Exception:  # noqa: BLE001
                pass
            finally:
                cls._producer = None
