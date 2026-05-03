from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.services.streaming.event_stream_service import EventStreamService


class MartRefreshService:
    MATERIALIZED_VIEWS = [
        "mv_command_center_latest",
        "mv_structural_risk_drivers_latest",
        "mv_scenario_performance_90d",
        "mv_learning_calibration_rolling",
        "mv_strategy_memory_leaderboard",
    ]

    def __init__(self, db: Session):
        self.db = db

    def _matview_exists(self, view_name: str) -> bool:
        query = text(
            """
            SELECT 1
            FROM pg_matviews
            WHERE schemaname = 'public'
              AND matviewname = :view_name
            LIMIT 1
            """
        )
        row = self.db.execute(query, {"view_name": view_name}).first()
        return row is not None

    def refresh(self, *, concurrent: bool = False, company_id: int | None = None) -> Dict:
        started = datetime.now(timezone.utc)
        refreshed: List[str] = []
        skipped: List[str] = []
        failed: List[Dict[str, str]] = []

        for view_name in self.MATERIALIZED_VIEWS:
            if not self._matview_exists(view_name):
                skipped.append(view_name)
                continue
            sql = (
                f"REFRESH MATERIALIZED VIEW CONCURRENTLY {view_name}"
                if concurrent
                else f"REFRESH MATERIALIZED VIEW {view_name}"
            )
            try:
                self.db.execute(text(sql))
                self.db.commit()
                refreshed.append(view_name)
            except Exception as exc:  # noqa: BLE001
                self.db.rollback()
                failed.append({"view": view_name, "error": str(exc)})

        ended = datetime.now(timezone.utc)
        result = {
            "started_at": started.isoformat(),
            "completed_at": ended.isoformat(),
            "duration_seconds": round((ended - started).total_seconds(), 3),
            "refreshed": refreshed,
            "skipped": skipped,
            "failed": failed,
            "ok": len(failed) == 0,
        }
        result["stream"] = EventStreamService.publish_analytics_update(
            company_id=int(company_id or 0),
            update_type="analytics.materialized_views.refreshed",
            payload={
                "concurrent": bool(concurrent),
                "refreshed": refreshed,
                "skipped": skipped,
                "failed": failed,
            },
        )
        return result
