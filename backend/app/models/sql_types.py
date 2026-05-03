from __future__ import annotations

from sqlalchemy import JSON
from sqlalchemy.dialects.postgresql import JSONB


def structured_json_type():
    """
    Postgres uses JSONB for indexing and operators.
    Other dialects fall back to generic JSON to preserve local/test compatibility.
    """
    return JSON(none_as_null=True).with_variant(JSONB(none_as_null=True), "postgresql")
