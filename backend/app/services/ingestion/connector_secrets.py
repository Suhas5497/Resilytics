from __future__ import annotations

from typing import Any, Dict, Tuple

from app.services.platform.secret_manager import redact_secret_text


SECRET_FIELD_NAMES = {
    "access_token",
    "api_key",
    "apikey",
    "authorization",
    "bearer_token",
    "connection_uri",
    "password",
    "secret",
    "secret_key",
    "token",
    "oauth_session",
    "x-shopify-access-token",
}

SECRET_FIELD_TOKENS = (
    "access_token",
    "api_key",
    "apikey",
    "authorization",
    "bearer",
    "connection_uri",
    "dsn",
    "password",
    "secret",
    "token",
)


def _normalize_key(value: Any) -> str:
    return str(value or "").strip().lower().replace("-", "_")


def is_secret_field(key: Any) -> bool:
    normalized = _normalize_key(key)
    if not normalized:
        return False
    if normalized in SECRET_FIELD_NAMES:
        return True
    return any(token in normalized for token in SECRET_FIELD_TOKENS)


def partition_connector_config(payload: Any) -> Tuple[Any, Any]:
    if isinstance(payload, dict):
        sanitized: Dict[str, Any] = {}
        secrets: Dict[str, Any] = {}
        for raw_key, raw_value in payload.items():
            key = str(raw_key)
            if is_secret_field(key):
                if raw_value not in (None, "", {}, []):
                    secrets[key] = raw_value
                continue

            child_sanitized, child_secrets = partition_connector_config(raw_value)
            if child_sanitized not in (None, {}, []):
                sanitized[key] = child_sanitized
            elif isinstance(raw_value, (str, int, float, bool)):
                sanitized[key] = raw_value

            if child_secrets not in (None, {}, []):
                secrets[key] = child_secrets
        return sanitized, secrets

    if isinstance(payload, list):
        sanitized_list = []
        secret_list = []
        has_secret = False
        has_sanitized = False
        for item in payload:
            child_sanitized, child_secrets = partition_connector_config(item)
            sanitized_list.append(child_sanitized)
            secret_list.append(child_secrets)
            has_sanitized = has_sanitized or child_sanitized not in (None, {}, [])
            has_secret = has_secret or child_secrets not in (None, {}, [])
        return (sanitized_list if has_sanitized else []), (secret_list if has_secret else [])

    return payload, None


def merge_runtime_config(base: Any, secrets: Any) -> Any:
    if secrets in (None, {}, []):
        return base
    if base in (None, {}, []):
        return secrets

    if isinstance(base, dict) and isinstance(secrets, dict):
        merged = dict(base)
        for key, value in secrets.items():
            merged[key] = merge_runtime_config(merged.get(key), value)
        return merged

    if isinstance(base, list) and isinstance(secrets, list):
        merged = list(base)
        max_len = max(len(merged), len(secrets))
        while len(merged) < max_len:
            merged.append(None)
        for idx, value in enumerate(secrets):
            merged[idx] = merge_runtime_config(merged[idx], value)
        return merged

    return secrets


def redact_secret_payload(payload: Any) -> Any:
    if isinstance(payload, dict):
        redacted: Dict[str, Any] = {}
        for key, value in payload.items():
            if is_secret_field(key):
                redacted[str(key)] = "[REDACTED]"
                continue
            redacted[str(key)] = redact_secret_payload(value)
        return redacted

    if isinstance(payload, list):
        return [redact_secret_payload(item) for item in payload]

    if isinstance(payload, str):
        return redact_secret_text(payload)

    return payload
