from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import uuid
from pathlib import Path
from typing import Any, Dict, Optional

from rq.exceptions import NoSuchJobError
from rq.job import Job
from sqlalchemy.orm import Session

from app.models.fact_async_job import FactAsyncJob
from app.models.fact_ingestion_run import FactIngestionRun
from app.services.ingestion.connector_secrets import partition_connector_config, redact_secret_payload
from app.services.platform.secret_manager import SecretManager, redact_secret_text
from app.services.queue.rq_queue import QUEUE_NAMES, _queue_defaults, enqueue_job, get_queue, get_redis_connection


ACTIVE_JOB_STATUSES = {"queued", "running"}
TERMINAL_JOB_STATUSES = {"completed", "failed", "cancelled"}
JOB_STATUS_VALUES = ACTIVE_JOB_STATUSES | TERMINAL_JOB_STATUSES
QUEUED_JOB_STALE_GRACE_SECONDS = 60


@dataclass(frozen=True)
class JobDefinition:
    job_type: str
    queue_name: str
    function_path: str


JOB_DEFINITIONS: dict[str, JobDefinition] = {
    "scenario_simulation": JobDefinition(
        job_type="scenario_simulation",
        queue_name=QUEUE_NAMES.simulations,
        function_path="app.workers.worker_simulations.execute_scenario_simulation",
    ),
    "shock_simulation": JobDefinition(
        job_type="shock_simulation",
        queue_name=QUEUE_NAMES.simulations,
        function_path="app.workers.worker_simulations.execute_shock_simulation",
    ),
    "connector_ingestion": JobDefinition(
        job_type="connector_ingestion",
        queue_name=QUEUE_NAMES.ingestion,
        function_path="app.workers.worker_ingestion.execute_connector_ingestion",
    ),
    "shopify_marketplace_ingestion": JobDefinition(
        job_type="shopify_marketplace_ingestion",
        queue_name=QUEUE_NAMES.ingestion,
        function_path="app.workers.worker_ingestion.execute_shopify_marketplace_ingestion",
    ),
    "warehouse_pipeline": JobDefinition(
        job_type="warehouse_pipeline",
        queue_name=QUEUE_NAMES.analytics,
        function_path="app.workers.worker_analytics.execute_warehouse_pipeline",
    ),
    "intelligence_recompute": JobDefinition(
        job_type="intelligence_recompute",
        queue_name=QUEUE_NAMES.analytics,
        function_path="app.workers.worker_analytics.execute_intelligence_recompute",
    ),
}


def _safe_json_loads(payload: Any, default: Any) -> Any:
    if payload is None:
        return default
    if isinstance(payload, (dict, list)):
        return payload
    if not isinstance(payload, str):
        return default
    try:
        return json.loads(payload)
    except json.JSONDecodeError:
        return default


class AsyncJobService:
    """
    Durable Postgres job ledger backed by Redis/RQ execution.
    API requests enqueue work and workers update lifecycle state in Postgres.
    """

    def __init__(self, db: Session):
        self.db = db

    @staticmethod
    def _normalize_payload(payload: Dict[str, Any] | None) -> Dict[str, Any]:
        normalized = payload or {}
        return json.loads(json.dumps(normalized, sort_keys=True, separators=(",", ":"), default=str))

    @classmethod
    def _payload_hash(cls, payload: Dict[str, Any]) -> str:
        serialized = json.dumps(cls._normalize_payload(payload), sort_keys=True, separators=(",", ":"), default=str)
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()

    @staticmethod
    def _definition(job_type: str) -> JobDefinition:
        definition = JOB_DEFINITIONS.get(str(job_type or "").strip().lower())
        if definition is None:
            raise ValueError(f"Unsupported async job type: {job_type}")
        return definition

    @staticmethod
    def _prepare_storage_payload(job_type: str, payload: Dict[str, Any]) -> tuple[Dict[str, Any], str | None]:
        normalized = AsyncJobService._normalize_payload(payload)
        encrypted_request_json = None
        sanitized = normalized

        if job_type == "connector_ingestion":
            sanitized = dict(normalized)
            config = normalized.get("config") if isinstance(normalized.get("config"), dict) else {}
            sanitized_config, _secret_config = partition_connector_config(config)
            sanitized["config"] = sanitized_config or {}
            encrypted_request_json = SecretManager.from_env().encrypt_json(normalized)

        return sanitized, encrypted_request_json

    @staticmethod
    def _job_urls(job_id: str) -> Dict[str, str]:
        return {
            "status": f"/api/v2/jobs/{job_id}",
            "result": f"/api/v2/jobs/{job_id}/result",
        }

    @staticmethod
    def _utc_now() -> datetime:
        return datetime.now(timezone.utc)

    @staticmethod
    def _coerce_utc(value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    def _active_job_stale_grace_seconds(self, row: FactAsyncJob) -> int:
        if str(row.status or "").strip().lower() == "queued" and row.started_at is None:
            return QUEUED_JOB_STALE_GRACE_SECONDS
        queue_name = str(row.queue_name or "").strip().lower()
        if queue_name:
            try:
                return max(120, int(_queue_defaults(queue_name).timeout_seconds) + 60)
            except Exception:  # noqa: BLE001
                pass
        return 120

    def _rq_status_matches_queue_membership(self, *, queue_name: str, job_id: str, status: str) -> bool | None:
        normalized_queue = queue_name.strip().lower()
        normalized_status = status.strip().lower()
        if not normalized_queue or not job_id or normalized_status not in {"queued", "started", "scheduled", "deferred"}:
            return None
        try:
            queue = get_queue(normalized_queue)
        except Exception:  # noqa: BLE001
            return None

        if normalized_status == "queued":
            try:
                return job_id in set(queue.job_ids)
            except Exception:  # noqa: BLE001
                return None

        registry_attr = {
            "started": "started_job_registry",
            "scheduled": "scheduled_job_registry",
            "deferred": "deferred_job_registry",
        }.get(normalized_status)
        if not registry_attr:
            return None
        registry = getattr(queue, registry_attr, None)
        if registry is None:
            return None
        try:
            return job_id in set(registry.get_job_ids())
        except Exception:  # noqa: BLE001
            return None

    def _rq_job_status(self, row: FactAsyncJob) -> str | None:
        rq_job_id = str(row.rq_job_id or row.job_id or "").strip()
        if not rq_job_id:
            return None
        try:
            connection = get_redis_connection()
        except Exception:  # noqa: BLE001
            return "unavailable"
        try:
            job = Job.fetch(rq_job_id, connection=connection)
        except NoSuchJobError:
            return None
        except Exception:  # noqa: BLE001
            return "unavailable"
        try:
            status = str(job.get_status(refresh=True) or "").strip().lower()
        except Exception:  # noqa: BLE001
            return "unavailable"
        membership = self._rq_status_matches_queue_membership(
            queue_name=str(row.queue_name or ""),
            job_id=rq_job_id,
            status=status,
        )
        if membership is False:
            return None
        return status or None

    def _build_ingestion_result(self, *, company_id: int, result_ref: Dict[str, Any]) -> Dict[str, Any] | None:
        ingestion_run_id = int(result_ref.get("ingestion_run_id") or 0)
        if ingestion_run_id <= 0:
            return None
        run_row = (
            self.db.query(FactIngestionRun)
            .filter(
                FactIngestionRun.company_id == company_id,
                FactIngestionRun.id == ingestion_run_id,
            )
            .first()
        )
        if run_row is None:
            return None
        return {
            "ingestion_run_id": int(run_row.id),
            "run_kind": run_row.run_kind,
            "source_type": run_row.source_type,
            "source_name": run_row.source_name,
            "status": run_row.status,
            "rows_input": int(run_row.rows_input or 0),
            "rows_output": int(run_row.rows_output or 0),
            "rows_inserted": int(run_row.rows_inserted or 0),
            "rows_skipped": int(run_row.rows_skipped or 0),
            "validation": _safe_json_loads(run_row.validation_json, {}),
            "summary": _safe_json_loads(run_row.summary_json, {}),
            "error_message": run_row.error_message,
            "started_at": str(run_row.started_at) if run_row.started_at else None,
            "completed_at": str(run_row.completed_at) if run_row.completed_at else None,
        }

    def _resolve_result_payload(self, *, company_id: int, row: FactAsyncJob) -> Dict[str, Any] | None:
        result_ref = _safe_json_loads(row.result_ref, {})
        result_type = str((result_ref or {}).get("type") or "").strip().lower()
        if result_type == "scenario_run":
            from app.services.simulation.scenario_run_service import ScenarioRunService

            scenario_run_id = str(result_ref.get("scenario_run_id") or "").strip()
            payload = ScenarioRunService(self.db).get_run(company_id=company_id, scenario_run_id=scenario_run_id)
            if payload and str(payload.get("status") or "").strip().lower() == "completed":
                return payload
        elif result_type == "shock_run":
            from app.services.simulation.strategic_shock_simulation_service import StrategicShockSimulationService

            shock_run_id = str(result_ref.get("shock_run_id") or "").strip()
            payload = StrategicShockSimulationService(self.db).get_run(company_id=company_id, shock_run_id=shock_run_id)
            if payload and str(payload.get("status") or "").strip().lower() == "completed":
                return payload
        elif result_type == "ingestion_run":
            payload = self._build_ingestion_result(company_id=company_id, result_ref=result_ref)
            if payload and str(payload.get("status") or "").strip().lower() == "completed":
                return payload

        stored = _safe_json_loads(row.result_json, None)
        if isinstance(stored, dict) and stored:
            return stored
        return None

    def _reconcile_active_job(self, row: FactAsyncJob) -> FactAsyncJob:
        if row.status not in ACTIVE_JOB_STATUSES:
            return row

        rq_status = self._rq_job_status(row)
        if rq_status in {"queued", "started", "scheduled", "deferred"}:
            return row
        if rq_status == "unavailable":
            return row

        company_id = int(row.company_id)
        resolved_result = self._resolve_result_payload(company_id=company_id, row=row)
        if rq_status in {"finished", "complete", "completed"}:
            if resolved_result is not None:
                self.mark_completed(row=row, result=resolved_result, result_ref=_safe_json_loads(row.result_ref, None))
                return row
            self.mark_failed(
                row=row,
                error_message="Async queue finished the job but no result payload was persisted. Please retry the request.",
                dead_letter=True,
            )
            return row
        if rq_status in {"failed", "stopped"}:
            self.mark_failed(
                row=row,
                error_message="Async queue marked the job as failed before a result was persisted. Please retry the request.",
                dead_letter=True,
            )
            return row
        if rq_status in {"canceled", "cancelled"}:
            self.mark_cancelled(row=row)
            return row

        if resolved_result is not None:
            self.mark_completed(row=row, result=resolved_result, result_ref=_safe_json_loads(row.result_ref, None))
            return row

        anchor = self._coerce_utc(row.started_at) or self._coerce_utc(row.created_at)
        if anchor is None:
            return row
        age_seconds = (self._utc_now() - anchor).total_seconds()
        if age_seconds < float(self._active_job_stale_grace_seconds(row)):
            return row

        self.mark_failed(
            row=row,
            error_message="Async queue record was lost before the job completed. Please retry the request.",
            dead_letter=True,
        )
        return row

    def _active_duplicate(self, *, company_id: int, job_type: str, payload_hash: str) -> Optional[FactAsyncJob]:
        rows = (
            self.db.query(FactAsyncJob)
            .filter(
                FactAsyncJob.company_id == company_id,
                FactAsyncJob.job_type == job_type,
                FactAsyncJob.payload_hash == payload_hash,
                FactAsyncJob.status.in_(sorted(ACTIVE_JOB_STATUSES)),
            )
            .order_by(FactAsyncJob.created_at.desc())
            .all()
        )
        for row in rows:
            reconciled = self._reconcile_active_job(row)
            if reconciled.status in ACTIVE_JOB_STATUSES:
                return reconciled
        return None

    def submit_job(
        self,
        *,
        company_id: int,
        job_type: str,
        payload: Dict[str, Any],
        submitted_by: str | None = None,
        result_ref: Dict[str, Any] | None = None,
        idempotency_payload: Dict[str, Any] | None = None,
    ) -> Dict[str, Any]:
        definition = self._definition(job_type)
        normalized_payload = self._normalize_payload(payload)
        payload_hash = self._payload_hash(idempotency_payload or normalized_payload)
        duplicate = self._active_duplicate(company_id=company_id, job_type=definition.job_type, payload_hash=payload_hash)
        if duplicate is not None:
            return self._serialize_job(duplicate)

        sanitized_payload, encrypted_request_json = self._prepare_storage_payload(definition.job_type, normalized_payload)
        row = FactAsyncJob(
            job_id=uuid.uuid4().hex,
            company_id=company_id,
            job_type=definition.job_type,
            status="queued",
            queue_name=definition.queue_name,
            payload_hash=payload_hash,
            submitted_by=(submitted_by or "system")[:120],
            request_json=json.dumps(sanitized_payload, sort_keys=True),
            encrypted_request_json=encrypted_request_json,
            result_ref=json.dumps(result_ref, sort_keys=True) if result_ref else None,
            attempts=0,
        )
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)

        try:
            queue_result = enqueue_job(
                queue_name=definition.queue_name,
                job_id=row.job_id,
                function_path=definition.function_path,
                kwargs={"job_id": row.job_id},
            )
            row.rq_job_id = str(queue_result.get("job_id") or row.job_id)
            row.lock_owner = definition.queue_name
            self.db.add(row)
            self.db.commit()
            self.db.refresh(row)
            return self._serialize_job(row)
        except Exception as exc:  # noqa: BLE001
            row.status = "failed"
            row.error_message = redact_secret_text(str(exc))
            row.completed_at = datetime.now(timezone.utc)
            row.dead_lettered_at = row.completed_at
            row.lock_owner = None
            self.db.add(row)
            self.db.commit()
            raise RuntimeError(f"Async queue submission failed: {redact_secret_text(str(exc))}") from exc

    def submit_warehouse_pipeline(
        self,
        company_id: int,
        dataset: str = "sales_batches",
        source_type: str = "csv",
        include_ingestion: bool = False,
        submitted_by: str | None = None,
    ) -> Dict[str, Any]:
        return self.submit_job(
            company_id=company_id,
            job_type="warehouse_pipeline",
            payload={
                "company_id": company_id,
                "dataset": dataset,
                "source_type": source_type,
                "include_ingestion": bool(include_ingestion),
            },
            submitted_by=submitted_by,
        )

    def submit_shopify_marketplace_ingestion(
        self,
        company_id: int,
        dataset: str = "shopify_apps",
        include_reviews: bool = False,
        reviews_chunk_size: int = 50000,
        max_review_rows: Optional[int] = None,
        submitted_by: str | None = None,
    ) -> Dict[str, Any]:
        return self.submit_job(
            company_id=company_id,
            job_type="shopify_marketplace_ingestion",
            payload={
                "company_id": company_id,
                "dataset": dataset,
                "include_reviews": bool(include_reviews),
                "reviews_chunk_size": int(reviews_chunk_size),
                "max_review_rows": int(max_review_rows) if max_review_rows is not None else None,
            },
            submitted_by=submitted_by,
        )

    def submit_scenario_run(
        self,
        *,
        company_id: int,
        user_id: int | None,
        question: str,
        assumptions: Dict[str, Any] | None = None,
        iterations: int = 10000,
        lambda_risk: float = 0.6,
        submitted_by: str | None = None,
    ) -> Dict[str, Any]:
        scenario_run_id = uuid.uuid4().hex
        request_signature = {
            "company_id": company_id,
            "user_id": user_id,
            "question": question,
            "assumptions": assumptions or {},
            "iterations": int(iterations),
            "lambda_risk": float(lambda_risk),
        }
        return self.submit_job(
            company_id=company_id,
            job_type="scenario_simulation",
            payload={
                "company_id": company_id,
                "user_id": user_id,
                "question": question,
                "assumptions": assumptions or {},
                "iterations": int(iterations),
                "lambda_risk": float(lambda_risk),
                "scenario_run_id": scenario_run_id,
            },
            submitted_by=submitted_by or (f"user:{user_id}" if user_id is not None else "user:unknown"),
            result_ref={"type": "scenario_run", "scenario_run_id": scenario_run_id},
            idempotency_payload=request_signature,
        )

    def submit_shock_simulation(
        self,
        *,
        company_id: int,
        user_id: int | None,
        question: str | None = None,
        shock_type: str | None = None,
        percentage_change: float | None = None,
        affected_product: str | None = None,
        affected_customer: str | None = None,
        time_horizon_days: int = 90,
        confidence_assumption: float = 0.72,
        downside_threshold_pct: float = 15.0,
        assumptions: Dict[str, Any] | None = None,
        iterations: int = 10000,
        submitted_by: str | None = None,
    ) -> Dict[str, Any]:
        shock_run_id = uuid.uuid4().hex
        request_signature = {
            "company_id": company_id,
            "user_id": user_id,
            "question": question,
            "shock_type": shock_type,
            "percentage_change": percentage_change,
            "affected_product": affected_product,
            "affected_customer": affected_customer,
            "time_horizon_days": int(time_horizon_days),
            "confidence_assumption": float(confidence_assumption),
            "downside_threshold_pct": float(downside_threshold_pct),
            "assumptions": assumptions or {},
            "iterations": int(iterations),
        }
        return self.submit_job(
            company_id=company_id,
            job_type="shock_simulation",
            payload={
                "company_id": company_id,
                "user_id": user_id,
                "question": question,
                "shock_type": shock_type,
                "percentage_change": percentage_change,
                "affected_product": affected_product,
                "affected_customer": affected_customer,
                "time_horizon_days": int(time_horizon_days),
                "confidence_assumption": float(confidence_assumption),
                "downside_threshold_pct": float(downside_threshold_pct),
                "assumptions": assumptions or {},
                "iterations": int(iterations),
                "shock_run_id": shock_run_id,
            },
            submitted_by=submitted_by or (f"user:{user_id}" if user_id is not None else "user:unknown"),
            result_ref={"type": "shock_run", "shock_run_id": shock_run_id},
            idempotency_payload=request_signature,
        )

    def submit_connector_ingestion(
        self,
        *,
        company_id: int,
        connector_type: str,
        config: Dict[str, Any],
        source_name: str,
        connector_registry_id: int | None = None,
        refresh_warehouse: bool = True,
        submitted_by: str | None = None,
    ) -> Dict[str, Any]:
        return self.submit_job(
            company_id=company_id,
            job_type="connector_ingestion",
            payload={
                "company_id": company_id,
                "connector_type": connector_type,
                "config": config or {},
                "source_name": source_name,
                "connector_registry_id": int(connector_registry_id) if connector_registry_id is not None else None,
                "refresh_warehouse": bool(refresh_warehouse),
            },
            submitted_by=submitted_by,
        )

    def submit_intelligence_recompute(
        self,
        *,
        company_id: int,
        reason: str,
        payload: Dict[str, Any] | None = None,
        submitted_by: str | None = None,
    ) -> Dict[str, Any]:
        return self.submit_job(
            company_id=company_id,
            job_type="intelligence_recompute",
            payload={
                "company_id": company_id,
                "reason": reason,
                "payload": payload or {},
            },
            submitted_by=submitted_by,
        )

    def _serialize_job(self, row: FactAsyncJob) -> Dict[str, Any]:
        return {
            "job_id": row.job_id,
            "company_id": int(row.company_id),
            "job_type": row.job_type,
            "queue_name": row.queue_name,
            "status": row.status,
            "attempts": int(row.attempts or 0),
            "payload_hash": row.payload_hash,
            "submitted_by": row.submitted_by,
            "result_ref": _safe_json_loads(row.result_ref, None),
            "error": row.error_message,
            "error_message": row.error_message,
            "dead_lettered": bool(row.dead_lettered_at),
            "created_at": str(row.created_at) if row.created_at else None,
            "started_at": str(row.started_at) if row.started_at else None,
            "completed_at": str(row.completed_at) if row.completed_at else None,
            "cancelled_at": str(row.cancelled_at) if row.cancelled_at else None,
            "urls": self._job_urls(row.job_id),
        }

    def get_job(self, company_id: int, job_id: str) -> Optional[Dict[str, Any]]:
        row = (
            self.db.query(FactAsyncJob)
            .filter(
                FactAsyncJob.company_id == company_id,
                FactAsyncJob.job_id == job_id,
            )
            .first()
        )
        if row is None:
            return None
        row = self._reconcile_active_job(row)
        payload = self._serialize_job(row)
        payload["request"] = _safe_json_loads(row.request_json, {})
        return payload

    def get_result(self, *, company_id: int, job_id: str) -> Optional[Dict[str, Any]]:
        row = (
            self.db.query(FactAsyncJob)
            .filter(
                FactAsyncJob.company_id == company_id,
                FactAsyncJob.job_id == job_id,
            )
            .first()
        )
        if row is None:
            return None
        row = self._reconcile_active_job(row)

        base = self._serialize_job(row)
        if row.status != "completed":
            return {
                **base,
                "result": None,
                "message": "Job has not completed yet." if row.status in ACTIVE_JOB_STATUSES else "Job did not complete successfully.",
            }

        return {
            **base,
            "result": self._resolve_result_payload(company_id=company_id, row=row) or _safe_json_loads(row.result_json, {}),
        }

    @staticmethod
    def resolve_dataset_dir(dataset: str) -> Optional[Path]:
        candidates = [
            Path(f"/code/app/data/{dataset}"),
            Path(__file__).resolve().parents[1] / "data" / dataset,
        ]
        return next((path for path in candidates if path.exists() and path.is_dir()), None)

    @staticmethod
    def _worker_payload(row: FactAsyncJob) -> Dict[str, Any]:
        if row.encrypted_request_json:
            return SecretManager.from_env().decrypt_json(row.encrypted_request_json, default={})
        return _safe_json_loads(row.request_json, {})

    def claim_job_for_execution(self, *, job_id: str, expected_job_type: str) -> tuple[FactAsyncJob, Dict[str, Any]]:
        row = self.db.query(FactAsyncJob).filter(FactAsyncJob.job_id == job_id).first()
        if row is None:
            raise ValueError("Async job not found.")
        if row.job_type != expected_job_type:
            raise ValueError(f"Async job type mismatch. Expected {expected_job_type}, found {row.job_type}.")
        if row.status == "cancelled":
            raise ValueError("Async job has been cancelled.")
        if row.status == "completed":
            return row, self._worker_payload(row)

        payload = self._worker_payload(row)
        payload_company_id = int(payload.get("company_id") or row.company_id)
        if payload_company_id != int(row.company_id):
            row.status = "failed"
            row.error_message = "Async job tenant context mismatch."
            row.completed_at = datetime.now(timezone.utc)
            row.dead_lettered_at = row.completed_at
            self.db.add(row)
            self.db.commit()
            raise ValueError("Async job tenant context mismatch.")

        row.status = "running"
        row.started_at = row.started_at or datetime.now(timezone.utc)
        row.completed_at = None
        row.cancelled_at = None
        row.error_message = None
        row.dead_lettered_at = None
        row.attempts = int(row.attempts or 0) + 1
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)
        return row, payload

    def mark_completed(
        self,
        *,
        row: FactAsyncJob,
        result: Dict[str, Any],
        result_ref: Dict[str, Any] | None = None,
    ) -> None:
        row.status = "completed"
        row.result_json = json.dumps(redact_secret_payload(result or {}), sort_keys=True)
        if result_ref is not None:
            row.result_ref = json.dumps(result_ref, sort_keys=True)
        row.error_message = None
        row.completed_at = datetime.now(timezone.utc)
        row.dead_lettered_at = None
        row.lock_owner = None
        row.lease_until = None
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)

    def mark_retrying(self, *, row: FactAsyncJob, error_message: str) -> None:
        row.status = "queued"
        row.error_message = redact_secret_text(error_message)
        row.completed_at = None
        row.lock_owner = None
        row.lease_until = None
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)

    def mark_failed(self, *, row: FactAsyncJob, error_message: str, dead_letter: bool) -> None:
        row.status = "failed"
        row.error_message = redact_secret_text(error_message)
        row.completed_at = datetime.now(timezone.utc)
        row.dead_lettered_at = row.completed_at if dead_letter else None
        row.lock_owner = None
        row.lease_until = None
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)

    def mark_cancelled(self, *, row: FactAsyncJob) -> None:
        row.status = "cancelled"
        row.cancelled_at = datetime.now(timezone.utc)
        row.completed_at = row.cancelled_at
        row.lock_owner = None
        row.lease_until = None
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)

    @staticmethod
    def process_queue_tick(*, worker_id: str = "rq-worker", lease_seconds: int = 0, max_jobs: int = 0) -> int:
        # Deprecated DB-polled worker path. Dedicated RQ worker processes should be used instead.
        _ = worker_id, lease_seconds, max_jobs
        return 0
