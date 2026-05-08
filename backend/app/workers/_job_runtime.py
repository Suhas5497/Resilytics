from __future__ import annotations

import logging
from typing import Any, Callable

from rq import get_current_job

from app.database import SessionLocal
from app.services.async_job_service import AsyncJobService
from app.services.platform.secret_manager import redact_secret_text

logger = logging.getLogger(__name__)


def _current_retries_left() -> int:
    job = get_current_job()
    if job is None:
        return 0
    try:
        return int(getattr(job, "retries_left", 0) or 0)
    except (TypeError, ValueError):
        return 0


def run_job(
    *,
    job_id: str,
    expected_job_type: str,
    executor: Callable[..., tuple[dict[str, Any], dict[str, Any] | None]],
) -> dict[str, Any]:
    db = SessionLocal()
    service = AsyncJobService(db)
    row = None
    try:
        row, payload = service.claim_job_for_execution(job_id=job_id, expected_job_type=expected_job_type)
        if row.status == "completed":
            return {
                "job_id": row.job_id,
                "status": row.status,
                "result_ref": service.get_job(company_id=int(row.company_id), job_id=row.job_id).get("result_ref"),
            }

        result, result_ref = executor(db=db, row=row, payload=payload)
        service.mark_completed(row=row, result=result, result_ref=result_ref)
        return {
            "job_id": row.job_id,
            "status": "completed",
            "result_ref": result_ref,
        }
    except Exception as exc:  # noqa: BLE001
        error_message = redact_secret_text(str(exc)) or "Async job execution failed."
        if row is not None:
            try:
                retries_left = _current_retries_left()
                if retries_left > 0:
                    service.mark_retrying(row=row, error_message=error_message)
                else:
                    service.mark_failed(row=row, error_message=error_message, dead_letter=True)
            except Exception as status_exc:  # noqa: BLE001
                logger.error("Failed to update job status for job_id=%s: %s", job_id, status_exc)
        raise
    finally:
        db.close()
