from __future__ import annotations

from datetime import date, timedelta
import os
from pathlib import Path
import re
from typing import Any, Dict, List, Set, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.fact_decision_log import FactDecisionLog
from app.models.fact_ingestion_run import FactIngestionRun
from app.models.fact_kpi_snapshot import FactKpiSnapshot
from app.models.fact_model_drift import FactModelDrift
from app.models.fact_sales import FactSales


def _tokenize(text: str) -> Set[str]:
    return set(re.findall(r"[a-z0-9]{3,}", (text or "").lower()))


def _to_excerpt(text: str, max_chars: int = 340) -> str:
    compact = re.sub(r"\s+", " ", (text or "").strip())
    if len(compact) <= max_chars:
        return compact
    return compact[: max_chars - 4].rstrip() + " ..."


class AssistantRetrievalService:
    """
    Retrieval context from project docs and analytics tables.
    """

    _doc_chunks_cache: List[Dict[str, Any]] | None = None

    def __init__(self, db: Session):
        self.db = db

    def retrieve(self, *, company_id: int, query: str, top_k_docs: int = 3) -> Dict[str, Any]:
        docs = self._search_docs(query=query, top_k=top_k_docs)
        tables = self._table_context(company_id=company_id)
        return {
            "docs": docs,
            "tables": tables,
        }

    @classmethod
    def _load_doc_chunks(cls) -> List[Dict[str, Any]]:
        if cls._doc_chunks_cache is not None:
            return cls._doc_chunks_cache

        repo_root = Path(__file__).resolve().parents[4]
        candidate_files: List[Path] = []
        docs_dir = repo_root / "docs"
        if docs_dir.exists() and docs_dir.is_dir():
            candidate_files.extend(sorted(docs_dir.glob("*.md")))
        readme = repo_root / "frontend" / "README.md"
        if readme.exists():
            candidate_files.append(readme)

        chunks: List[Dict[str, Any]] = []
        for file_path in candidate_files:
            try:
                text = file_path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue

            sections = cls._split_sections(text)
            for heading, body in sections:
                combined = f"{heading}\n{body}".strip()
                tokens = _tokenize(combined)
                if not tokens:
                    continue
                chunks.append(
                    {
                        "source": str(file_path.relative_to(repo_root)).replace(os.sep, "/"),
                        "heading": heading or file_path.stem,
                        "text": combined,
                        "tokens": tokens,
                    }
                )
        cls._doc_chunks_cache = chunks
        return chunks

    @staticmethod
    def _split_sections(text: str) -> List[Tuple[str, str]]:
        lines = (text or "").splitlines()
        sections: List[Tuple[str, str]] = []
        current_heading = ""
        buffer: List[str] = []

        def flush() -> None:
            nonlocal buffer, current_heading
            body = "\n".join(buffer).strip()
            if body:
                sections.append((current_heading, body))
            buffer = []

        for line in lines:
            if line.lstrip().startswith("#"):
                flush()
                current_heading = line.lstrip("# ").strip()
                continue
            buffer.append(line)
        flush()
        return sections

    def _search_docs(self, *, query: str, top_k: int = 3) -> List[Dict[str, Any]]:
        chunks = self._load_doc_chunks()
        if not chunks:
            return []

        q_tokens = _tokenize(query)
        if not q_tokens:
            return []

        scored: List[Tuple[float, Dict[str, Any]]] = []
        for chunk in chunks:
            overlap = q_tokens.intersection(chunk["tokens"])
            if not overlap:
                continue
            score = (len(overlap) / len(q_tokens)) + (len(overlap) / max(1, len(chunk["tokens"])) * 3.0)
            if query.lower().find((chunk.get("heading") or "").lower()) >= 0:
                score += 0.15
            scored.append((score, chunk))

        scored.sort(key=lambda item: item[0], reverse=True)
        top = scored[: max(1, min(6, top_k))]
        return [
            {
                "source": row["source"],
                "heading": row["heading"] or "Section",
                "score": round(score, 4),
                "excerpt": _to_excerpt(row["text"]),
            }
            for score, row in top
        ]

    def _table_context(self, *, company_id: int) -> Dict[str, Any]:
        sales_rows = int(
            self.db.query(func.count(FactSales.id))
            .filter(FactSales.company_id == company_id)
            .scalar()
            or 0
        )
        latest_snapshot = (
            self.db.query(func.max(FactKpiSnapshot.snapshot_date))
            .filter(FactKpiSnapshot.company_id == company_id)
            .scalar()
        )
        latest_drift = (
            self.db.query(func.max(FactModelDrift.drift_date))
            .filter(FactModelDrift.company_id == company_id)
            .scalar()
        )
        recent_decisions = int(
            self.db.query(func.count(FactDecisionLog.id))
            .filter(
                FactDecisionLog.company_id == company_id,
                FactDecisionLog.created_at >= (date.today() - timedelta(days=30)),
            )
            .scalar()
            or 0
        )
        recent_ingestion_runs = (
            self.db.query(FactIngestionRun.status, func.count(FactIngestionRun.id).label("count"))
            .filter(
                FactIngestionRun.company_id == company_id,
                FactIngestionRun.started_at >= (date.today() - timedelta(days=30)),
            )
            .group_by(FactIngestionRun.status)
            .all()
        )
        return {
            "sales_rows_total": sales_rows,
            "latest_kpi_snapshot_date": str(latest_snapshot) if latest_snapshot else None,
            "latest_drift_date": str(latest_drift) if latest_drift else None,
            "recent_decisions_30d": recent_decisions,
            "ingestion_runs_30d_by_status": {
                str(row.status): int(row.count or 0) for row in recent_ingestion_runs
            },
        }
