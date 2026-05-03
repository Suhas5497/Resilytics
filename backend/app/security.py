import hmac
import os
from typing import Optional

from fastapi import Header, HTTPException


def require_internal_api_key(x_internal_api_key: Optional[str] = Header(default=None)) -> None:
    """
    Protects sensitive write endpoints with a simple internal API key.
    Set INTERNAL_API_KEY in environment for production.
    """
    required = os.getenv("INTERNAL_API_KEY")
    if not required:
        raise HTTPException(
            status_code=503,
            detail="INTERNAL_API_KEY is not configured on server.",
        )

    if not x_internal_api_key or not hmac.compare_digest(x_internal_api_key, required):
        raise HTTPException(status_code=401, detail="Invalid internal API key.")
