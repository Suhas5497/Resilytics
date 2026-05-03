from __future__ import annotations

import base64
import hashlib
import json
import os
import re
from functools import lru_cache
from typing import Any, Mapping

from cryptography.fernet import Fernet, InvalidToken


ENCRYPTED_PREFIX = "enc:v1:"
SECRET_ENV_NAME = "SECRET_ENCRYPTION_KEY"
LEGACY_SECRET_ENV_NAME = "APP_ENCRYPTION_KEY"

_CONNECTION_URI_RE = re.compile(
    r"(?P<scheme>(?:postgres(?:ql)?|mysql|mariadb|snowflake|bigquery|sqlite|duckdb|redshift|oracle|mssql)"
    r"(?:\+\w+)?)://(?P<credentials>[^@\s]+)@",
    re.IGNORECASE,
)


def _normalize_fernet_key(secret: str) -> bytes:
    raw = (secret or "").strip().encode("utf-8")
    if not raw:
        raise RuntimeError(f"Missing encryption secret. Set {SECRET_ENV_NAME}.")
    try:
        Fernet(raw)
        return raw
    except Exception:  # noqa: BLE001
        digest = hashlib.sha256(raw).digest()
        return base64.urlsafe_b64encode(digest)


def _redact_connection_uris(text: str) -> str:
    return _CONNECTION_URI_RE.sub(lambda match: f"{match.group('scheme')}://***:***@", text)


def redact_secret_text(text: str | None) -> str | None:
    if text is None:
        return None
    redacted = _redact_connection_uris(str(text))
    redacted = re.sub(r"(?i)(authorization|x-shopify-access-token)\s*[:=]\s*([^\s,;]+)", r"\1=[REDACTED]", redacted)
    redacted = re.sub(r"(?i)(access_token|api_key|secret_key|password|bearer_token)\s*[:=]\s*([^\s,;]+)", r"\1=[REDACTED]", redacted)
    return redacted


class _LegacySecretManager:
    @staticmethod
    def available() -> bool:
        return bool(os.getenv(LEGACY_SECRET_ENV_NAME, "").strip())

    @staticmethod
    @lru_cache(maxsize=1)
    def _fernet() -> Fernet:
        secret = os.getenv(LEGACY_SECRET_ENV_NAME, "").strip()
        if not secret:
            raise RuntimeError(f"Missing legacy encryption secret. Set {LEGACY_SECRET_ENV_NAME}.")
        return Fernet(_normalize_fernet_key(secret))

    @classmethod
    def decrypt_text(cls, value: str) -> str:
        if not value.startswith(ENCRYPTED_PREFIX):
            return value
        payload = value[len(ENCRYPTED_PREFIX) :]
        return cls._fernet().decrypt(payload.encode("utf-8")).decode("utf-8")

    @classmethod
    def reset_cache(cls) -> None:
        cls._fernet.cache_clear()


class SecretManager:
    def __init__(self, secret: str):
        self._fernet = Fernet(_normalize_fernet_key(secret))

    @classmethod
    @lru_cache(maxsize=1)
    def from_env(cls) -> "SecretManager":
        secret = os.getenv(SECRET_ENV_NAME, "").strip()
        if not secret:
            raise RuntimeError(f"Missing encryption secret. Set {SECRET_ENV_NAME}.")
        return cls(secret)

    @classmethod
    def reset_cache(cls) -> None:
        cls.from_env.__func__.cache_clear()

    @staticmethod
    def is_encrypted(value: str | None) -> bool:
        return bool(value) and str(value).startswith(ENCRYPTED_PREFIX)

    def encrypt_text(self, value: str) -> str:
        if not value:
            return value
        if self.is_encrypted(value):
            return value
        token = self._fernet.encrypt(value.encode("utf-8")).decode("utf-8")
        return f"{ENCRYPTED_PREFIX}{token}"

    def decrypt_text(self, value: str, *, allow_legacy: bool = False) -> str:
        if not value:
            return value
        if not self.is_encrypted(value):
            return value
        payload = value[len(ENCRYPTED_PREFIX) :]
        try:
            return self._fernet.decrypt(payload.encode("utf-8")).decode("utf-8")
        except InvalidToken:
            if allow_legacy and _LegacySecretManager.available():
                return _LegacySecretManager.decrypt_text(value)
            raise ValueError(f"Stored secret cannot be decrypted with current {SECRET_ENV_NAME}.")

    def encrypt_json(self, payload: Mapping[str, Any] | list[Any] | dict[str, Any]) -> str:
        serialized = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return self.encrypt_text(serialized)

    def decrypt_json(
        self,
        value: str | None,
        *,
        default: Any,
        allow_legacy: bool = False,
    ) -> Any:
        if value is None:
            return default
        decrypted = self.decrypt_text(value, allow_legacy=allow_legacy)
        if decrypted == value and not self.is_encrypted(value):
            try:
                return json.loads(decrypted)
            except json.JSONDecodeError:
                return default
        try:
            return json.loads(decrypted)
        except json.JSONDecodeError as exc:
            raise ValueError("Stored encrypted payload is not valid JSON.") from exc
