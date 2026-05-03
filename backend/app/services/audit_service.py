from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models.fact_audit_event import FactAuditEvent

logger = logging.getLogger("resilytics.audit")


def write_audit_event(
    db: Session,
    *,
    event_type: str,
    severity: str = "info",
    source: str = "api",
    company_id: Optional[int] = None,
    user_id: Optional[int] = None,
    ip_address: Optional[str] = None,
    request_id: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
) -> None:
    payload = json.dumps(metadata or {}, sort_keys=True) if metadata is not None else None
    row = FactAuditEvent(
        company_id=company_id,
        user_id=user_id,
        event_type=event_type,
        severity=severity,
        source=source,
        ip_address=ip_address,
        request_id=request_id,
        metadata_json=payload,
        created_at=datetime.now(timezone.utc),
    )
    db.add(row)
    db.flush()


def safe_write_audit_event(**kwargs) -> None:
    db = SessionLocal()
    try:
        write_audit_event(db, **kwargs)
        db.commit()
    except Exception:
        db.rollback()
        logger.exception("audit_event_write_failed", extra={"event_type": kwargs.get("event_type")})
    finally:
        db.close()
