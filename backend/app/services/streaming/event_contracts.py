from __future__ import annotations

from datetime import datetime, timezone
import uuid
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class StreamMetadata(BaseModel):
    trace_id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    schema_version: str = Field(default="v1")
    source_service: str = Field(default="resilytics-api")
    attempt: int = Field(default=0, ge=0, le=100)
    max_retries: int = Field(default=3, ge=0, le=100)
    tags: List[str] = Field(default_factory=list)


class StreamEnvelope(BaseModel):
    event_id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    event_type: str = Field(min_length=3, max_length=120)
    company_id: int = Field(ge=0)
    occurred_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    metadata: StreamMetadata = Field(default_factory=StreamMetadata)
    payload: Dict[str, Any] = Field(default_factory=dict)


def build_envelope(
    *,
    event_type: str,
    company_id: int,
    payload: Optional[Dict[str, Any]] = None,
    source_service: str = "resilytics-api",
    trace_id: str | None = None,
    attempt: int = 0,
    max_retries: int = 3,
    tags: Optional[List[str]] = None,
) -> Dict[str, Any]:
    envelope = StreamEnvelope(
        event_type=event_type,
        company_id=company_id,
        payload=payload or {},
        metadata=StreamMetadata(
            source_service=source_service,
            trace_id=trace_id or uuid.uuid4().hex,
            attempt=attempt,
            max_retries=max_retries,
            tags=tags or [],
        ),
    )
    return envelope.model_dump()


def parse_envelope(payload: Any) -> StreamEnvelope:
    return StreamEnvelope.model_validate(payload)
