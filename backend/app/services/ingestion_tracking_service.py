from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
from typing import Iterable, Optional

from sqlalchemy.orm import Session

from app.models.fact_ingestion_issue import FactIngestionIssue
from app.models.fact_ingestion_run import FactIngestionRun


@dataclass
class IngestionIssueInput:
    issue_type: str
    message: str
    severity: str = "warning"
    field_name: Optional[str] = None
    affected_rows: Optional[int] = None


class IngestionTrackingService:
    def __init__(self, db: Session):
        self.db = db

    def start_run(
        self,
        company_id: int,
        run_kind: str,
        source_type: str,
        source_name: Optional[str] = None,
    ) -> FactIngestionRun:
        # Keep run state consistent: close any dangling run of same type before starting a new one.
        dangling = (
            self.db.query(FactIngestionRun)
            .filter(
                FactIngestionRun.company_id == company_id,
                FactIngestionRun.run_kind == run_kind,
                FactIngestionRun.source_type == source_type,
                FactIngestionRun.status == "running",
            )
            .all()
        )
        if dangling:
            now = datetime.now(timezone.utc)
            for old in dangling:
                old.status = "failed"
                old.error_message = "Marked failed because a newer ingestion run started."
                old.completed_at = now
            self.db.commit()

        run = FactIngestionRun(
            company_id=company_id,
            run_kind=run_kind,
            source_type=source_type,
            source_name=source_name,
            status="running",
            started_at=datetime.now(timezone.utc),
        )
        self.db.add(run)
        self.db.commit()
        self.db.refresh(run)
        return run

    def add_issues(
        self,
        run: FactIngestionRun,
        issues: Iterable[IngestionIssueInput],
    ) -> None:
        payload = []
        for issue in issues:
            payload.append(
                FactIngestionIssue(
                    ingestion_run_id=run.id,
                    company_id=run.company_id,
                    issue_type=issue.issue_type,
                    severity=issue.severity,
                    field_name=issue.field_name,
                    message=issue.message,
                    affected_rows=issue.affected_rows,
                )
            )
        if payload:
            self.db.bulk_save_objects(payload)
            self.db.commit()

    def finalize_run(
        self,
        run: FactIngestionRun,
        status: str,
        rows_input: int = 0,
        rows_output: int = 0,
        rows_inserted: int = 0,
        rows_skipped: int = 0,
        validation: Optional[dict] = None,
        summary: Optional[dict] = None,
        error_message: Optional[str] = None,
    ) -> None:
        run.status = status
        run.rows_input = int(rows_input)
        run.rows_output = int(rows_output)
        run.rows_inserted = int(rows_inserted)
        run.rows_skipped = int(rows_skipped)
        run.validation_json = json.dumps(validation, sort_keys=True) if validation is not None else None
        run.summary_json = json.dumps(summary, sort_keys=True) if summary is not None else None
        run.error_message = error_message
        run.completed_at = datetime.now(timezone.utc)
        self.db.commit()
