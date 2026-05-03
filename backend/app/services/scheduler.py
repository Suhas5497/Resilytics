import logging
import os

from app.database import SessionLocal
from app.models.company import Company
from app.services.async_job_service import AsyncJobService
from app.services.intelligence.decision_evaluation_service import (
    DecisionEvaluationService,
)
from app.services.intelligence.drift_service import DriftService
from app.services.warehouse.kpi_snapshot_service import generate_kpi_snapshot
from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy import text
from sqlalchemy.orm import Session


scheduler = BackgroundScheduler()
logger = logging.getLogger("resilytics.scheduler")


def _run_with_leader_lock(lock_key: int, fn, job_name: str) -> None:
    lock_db: Session = SessionLocal()
    acquired = False
    try:
        acquired = bool(
            lock_db.execute(
                text("SELECT pg_try_advisory_lock(:k)"),
                {"k": int(lock_key)},
            ).scalar()
        )
        if not acquired:
            return
        fn()
    except Exception as exc:  # noqa: BLE001
        logger.exception("scheduler_job_failed job=%s error=%s", job_name, exc)
    finally:
        if acquired:
            try:
                lock_db.execute(
                    text("SELECT pg_advisory_unlock(:k)"),
                    {"k": int(lock_key)},
                )
            except Exception:
                pass
        lock_db.close()


def _env_flag(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def daily_snapshot_job():
    def _run() -> None:
        db: Session = SessionLocal()
        try:
            companies = db.query(Company).all()
            for company in companies:
                generate_kpi_snapshot(db, company.id)
        finally:
            db.close()

    _run_with_leader_lock(91001, _run, "daily_snapshot_job")


def intelligence_maintenance_job():
    def _run() -> None:
        db: Session = SessionLocal()
        try:
            companies = db.query(Company).all()
            evaluator = DecisionEvaluationService(db)
            drift = DriftService(db)

            for company in companies:
                evaluator.evaluate_company(
                    company_id=company.id,
                    min_age_days=7,
                    baseline_window_days=7,
                    outcome_window_days=7,
                    limit=200,
                )
                drift.detect(company_id=company.id, persist=True)
        finally:
            db.close()

    _run_with_leader_lock(91002, _run, "intelligence_maintenance_job")


def async_queue_worker_job():
    def _run() -> None:
        AsyncJobService.process_queue_tick(max_jobs=1)

    _run_with_leader_lock(91003, _run, "async_queue_worker_job")


def start_scheduler():
    if scheduler.running:
        logger.info("scheduler_start_skipped reason=already_running")
        return

    scheduler.add_job(
        daily_snapshot_job,
        id="daily_snapshot_job",
        trigger="cron",
        hour=2,
        minute=0,
        replace_existing=True,
        coalesce=True,
        max_instances=1,
    )
    if _env_flag("ENABLE_EMBEDDED_QUEUE_WORKER", default=False):
        scheduler.add_job(
            async_queue_worker_job,
            id="async_queue_worker_job",
            trigger="interval",
            seconds=5,
            replace_existing=True,
            coalesce=True,
            max_instances=1,
        )
    scheduler.add_job(
        intelligence_maintenance_job,
        id="intelligence_maintenance_job",
        trigger="cron",
        hour=2,
        minute=20,
        replace_existing=True,
        coalesce=True,
        max_instances=1,
    )
    scheduler.start()
    logger.info("scheduler_started jobs=%s", len(scheduler.get_jobs()))


def stop_scheduler() -> None:
    if not scheduler.running:
        logger.info("scheduler_stop_skipped reason=not_running")
        return

    try:
        scheduler.shutdown(wait=False)
        logger.info("scheduler_stopped")
    except Exception as exc:  # noqa: BLE001
        logger.exception("scheduler_shutdown_failed error=%s", exc)
