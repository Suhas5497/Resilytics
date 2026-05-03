from __future__ import annotations

import hmac
import os
from typing import Any, Dict, List

from sqlalchemy.orm import Session

from app.services.async_job_service import AsyncJobService
from app.services.intelligence.phase11_policy_engine import (
    Phase11PolicyConfig,
    Phase11PolicyEngine,
)


def is_internal_key_valid(provided_key: str | None) -> bool:
    expected = os.getenv("INTERNAL_API_KEY")
    if not expected:
        return False
    if not provided_key:
        return False
    return hmac.compare_digest(provided_key, expected)


class AssistantActionExecutor:
    """
    Executes controlled write actions requested through assistant chat.
    """

    def __init__(self, db: Session):
        self.db = db

    def execute(
        self,
        *,
        company_id: int,
        requested_actions: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        outcomes: List[Dict[str, Any]] = []
        for item in requested_actions:
            action = str(item.get("action") or "").strip().lower()
            params = item.get("params") or {}
            if action == "policy_run":
                outcomes.append(self._run_policy(company_id=company_id, params=params))
            elif action == "warehouse_pipeline":
                outcomes.append(self._run_pipeline(company_id=company_id, params=params))
            else:
                outcomes.append(
                    {
                        "action": action or "unknown",
                        "status": "error",
                        "error": "Unsupported action.",
                    }
                )
        return outcomes

    def _run_policy(self, *, company_id: int, params: Dict[str, Any]) -> Dict[str, Any]:
        config = Phase11PolicyConfig(
            risk_aversion_lambda=float(params.get("risk_aversion_lambda", 0.6)),
            min_confidence=float(params.get("min_confidence", 0.65)),
            max_downside_probability=float(params.get("max_downside_probability", 0.35)),
            top_k=max(1, min(10, int(params.get("top_k", 3)))),
            iterations=max(100, min(10000, int(params.get("iterations", 10000)))),
        )
        result = Phase11PolicyEngine(
            db=self.db,
            company_id=company_id,
            config=config,
        ).recommend(persist=True)
        return {
            "action": "policy_run",
            "status": "completed",
            "result": result,
        }

    def _run_pipeline(self, *, company_id: int, params: Dict[str, Any]) -> Dict[str, Any]:
        service = AsyncJobService(self.db)
        result = service.submit_warehouse_pipeline(
            company_id=company_id,
            dataset=str(params.get("dataset", "sales_batches")),
            source_type=str(params.get("source_type", "csv")),
            include_ingestion=bool(params.get("include_ingestion", True)),
            submitted_by="assistant:warehouse_pipeline",
        )
        return {
            "action": "warehouse_pipeline",
            "status": "queued",
            "result": result,
        }
