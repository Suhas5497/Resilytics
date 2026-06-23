"""
Resilytics AI Copilot -- Live 13-Question Audit (Pratap dataset)

Runs the 13 audit questions from docs/pratap_test_protocol.md / the copilot
master analysis prompt directly through the real in-process pipeline
(AskResilyticsService -> HybridAgentService -> IntentClassifier ->
PlannerService -> ToolRouter -> LLMAdapter -> GeminiLLMClient), the same
code path the live HTTP API uses. No HTTP server required.

Run from repo root:
  .venv/Scripts/python scripts/audit_copilot_pratap.py

Uses the real Postgres DB. Creates a temporary company __PRATAP_COPILOT_AUDIT__
and fully cleans up after itself, success or failure.
"""

from __future__ import annotations

import json
import sys
import textwrap
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

BACKEND_ROOT = Path(__file__).resolve().parents[1] / "backend"
REPO_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

import pandas as pd
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401 -- registers all ORM models + triggers .env load
from app.database import DATABASE_URL
from app.models.company import Company
from app.models.user import User
from app.services.assistant.ask_resilytics_service import AskResilyticsService
from app.services.warehouse.aggregation_service import recompute_daily_revenue
from app.services.warehouse.ingestion_service import ingest_sales_dataframe
from app.services.warehouse.kpi_snapshot_service import generate_kpi_snapshot

DATA_DIR = REPO_ROOT / "scripts" / "test_data" / "pratap"
PHASE1_CSV = DATA_DIR / "pratap_2019_2022_combined.csv"
PHASE2_CSV = DATA_DIR / "pratap_2023_2024_combined.csv"
COMPANY_NAME = "__PRATAP_COPILOT_AUDIT__"
W = 100

PHASE1_QUESTIONS = [
    ("Q1", "What is my biggest risk right now?"),
    ("Q2", "Which customer should I worry about most?"),
    ("Q3", "What happens if I lose my top customer?"),
    ("Q4", "Which month is most dangerous for my business?"),
    ("Q5", "How dependent am I on one region?"),
    ("Q6", "Is my revenue growth sustainable?"),
    ("Q7", "What are the top 3 things I should do this month?"),
    ("Q8", "What is my revenue forecast for next year?"),
    ("Q9", "Which product line should I grow?"),
    ("Q10", "Am I in danger of a business crisis?"),
]
PHASE2_QUESTIONS = [
    ("Q11", "What caused the crash in early 2023?"),
    ("Q12", "Are my risk scores improving?"),
    ("Q13", "How much did acting on your earlier warnings save me?"),
]


def _banner(msg: str) -> None:
    print("\n" + "=" * W)
    print("  " + msg)
    print("=" * W)


def _ingest(db, company_id: int, csv_path: Path) -> None:
    df = pd.read_csv(csv_path)
    result = ingest_sales_dataframe(db=db, company_id=company_id, df=df, source_name=csv_path.name)
    db.commit()
    print(f"     {csv_path.name}: {len(df):,} rows  modeled={result['rows_modeled']:,}")


def _run_pipeline(db, company_id: int) -> None:
    recompute_daily_revenue(db, company_id)
    generate_kpi_snapshot(db, company_id)
    db.commit()


def _ask_all(db, company_id: int, user_id: int, questions: list[tuple[str, str]]) -> None:
    service = AskResilyticsService(db)
    for qid, question in questions:
        _banner(f"{qid}: {question}")
        try:
            # Call hybrid.respond() directly (same code path .ask() uses internally)
            # so tool_plan/tool_trace/llm details aren't stripped by the public
            # response sanitizer -- needed to diagnose root cause, not just symptom.
            result = service.hybrid.respond(
                company_id=company_id,
                user_id=user_id,
                user_role="owner",
                question=question,
                iterations=400,
                response_style="balanced",
            )
        except Exception as exc:  # noqa: BLE001
            print(f"  EXCEPTION: {exc!r}")
            continue

        intent = result.get("intent") or {}
        intent_name = intent.get("name") or "?"
        tool_plan = result.get("tool_plan") or []
        llm_block = result.get("llm") or {}
        llm_used = result.get("llm_used")
        narrative = result.get("narrative") or result.get("answer") or ""
        mode = result.get("mode") or "?"

        print(f"  intent_name : {intent_name}")
        print(f"  tool_plan   : {tool_plan}")
        print(f"  mode        : {mode}")
        print(f"  llm_used    : {llm_used}   llm_block: {llm_block}")
        print(f"  word_count  : {len(str(narrative).split())}")
        print("  narrative:")
        print(textwrap.indent(textwrap.fill(str(narrative), width=W - 4), "    "))


def main() -> int:
    print(f"[db] {DATABASE_URL[:50]}...")
    engine = create_engine(DATABASE_URL, echo=False)
    Session = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    db = Session()

    existing = db.query(Company).filter_by(name=COMPANY_NAME).first()
    if existing:
        cid = existing.id
        print(f"[setup] reusing stale test company id={cid}, wiping data")
        for t in [
            "fact_model_drift", "fact_kpi_snapshot", "fact_daily_revenue",
            "fact_ingestion_issue", "fact_sales", "fact_dataset_version",
            "fact_model_weight", "fact_ingestion_run", "fact_intelligence_snapshot",
            "fact_risk_driver_contribution", "fact_root_cause_graph",
            "dim_region", "dim_customer", "dim_product",
        ]:
            try:
                db.execute(text(f"DELETE FROM {t} WHERE company_id = :c"), {"c": cid})
                db.commit()
            except Exception:
                db.rollback()
    else:
        co = Company(name=COMPANY_NAME, industry="auto_parts", country="IN")
        db.add(co)
        db.commit()
        db.refresh(co)
        cid = co.id
        print(f"[setup] test company created: id={cid}")

    user = db.query(User).filter_by(company_id=cid).first()
    if not user:
        user = User(
            company_id=cid,
            email=f"audit-{cid}@pratap-copilot-audit.local",
            full_name="Copilot Audit User",
            password_hash="!disabled!",
            role="owner",
        )
        db.add(user)
        db.commit()
        db.refresh(user)
    uid = user.id

    try:
        _banner("PHASE 1 INGEST  pratap_2019_2022_combined.csv")
        _ingest(db, cid, PHASE1_CSV)
        _run_pipeline(db, cid)

        _banner("PHASE 1 QUESTIONS (Q1-Q10)")
        _ask_all(db, cid, uid, PHASE1_QUESTIONS)

        _banner("PHASE 2 INGEST  pratap_2023_2024_combined.csv (appended)")
        _ingest(db, cid, PHASE2_CSV)
        _run_pipeline(db, cid)

        _banner("PHASE 2 QUESTIONS (Q11-Q13)")
        _ask_all(db, cid, uid, PHASE2_QUESTIONS)

    finally:
        print("\n[cleanup] removing test company and all data...")
        for t in [
            "fact_assistant_trace", "fact_model_drift", "fact_kpi_snapshot", "fact_daily_revenue",
            "fact_ingestion_issue", "fact_sales", "fact_dataset_version",
            "fact_model_weight", "fact_ingestion_run", "fact_intelligence_snapshot",
            "fact_risk_driver_contribution", "fact_root_cause_graph",
            "dim_region", "dim_customer", "dim_product",
        ]:
            try:
                db.execute(text(f"DELETE FROM {t} WHERE company_id = :c"), {"c": cid})
                db.commit()
            except Exception:
                db.rollback()
        try:
            db.execute(text("DELETE FROM users WHERE company_id = :c"), {"c": cid})
            db.execute(text("DELETE FROM companies WHERE id = :c"), {"c": cid})
            db.commit()
        except Exception:
            db.rollback()
        db.close()
        print("[cleanup] done")

    return 0


if __name__ == "__main__":
    sys.exit(main())
