from __future__ import annotations

from app.services.platform.secret_manager import ENCRYPTED_PREFIX, SecretManager


def encrypt_secret(value: str) -> str:
    return SecretManager.from_env().encrypt_text(value)


def decrypt_secret(value: str) -> str:
    return SecretManager.from_env().decrypt_text(value, allow_legacy=True)
