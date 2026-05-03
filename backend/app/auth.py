import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.user import User


ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "60"))
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login")
PASSWORD_HASH_SCHEME = "pbkdf2_sha256"
PASSWORD_HASH_ITERATIONS = int(os.getenv("PASSWORD_HASH_ITERATIONS", "120000"))
PASSWORD_MIN_VERIFY_ITERATIONS = int(os.getenv("PASSWORD_MIN_VERIFY_ITERATIONS", "10000"))


def _jwt_secret() -> str:
    secret = os.getenv("JWT_SECRET_KEY")
    if not secret:
        raise HTTPException(status_code=503, detail="JWT_SECRET_KEY is not configured.")
    return secret


def hash_password(password: str, iterations: int = PASSWORD_HASH_ITERATIONS) -> str:
    if len(password or "") < 8:
        raise ValueError("Password must be at least 8 characters long.")
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), iterations)
    return f"{PASSWORD_HASH_SCHEME}${iterations}${salt}${dk.hex()}"


def is_password_hash(stored_password: str) -> bool:
    return bool(stored_password and stored_password.startswith(f"{PASSWORD_HASH_SCHEME}$"))


def verify_password(plain_password: str, stored_password: str) -> bool:
    if not is_password_hash(stored_password):
        return False

    try:
        scheme, iter_str, salt, expected = stored_password.split("$", 3)
        if scheme != PASSWORD_HASH_SCHEME:
            return False
        iterations = int(iter_str)
        if iterations < PASSWORD_MIN_VERIFY_ITERATIONS:
            return False
    except ValueError:
        return False

    dk = hashlib.pbkdf2_hmac("sha256", plain_password.encode(), salt.encode(), iterations).hex()
    return hmac.compare_digest(dk, expected)


def password_needs_rehash(stored_password: str) -> bool:
    if not is_password_hash(stored_password):
        return True
    try:
        _, iter_str, _, _ = stored_password.split("$", 3)
        iterations = int(iter_str)
    except ValueError:
        return True
    return iterations < PASSWORD_HASH_ITERATIONS


def create_access_token(data: Dict[str, Any], expires_delta: Optional[timedelta] = None) -> str:
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + (expires_delta or timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES))
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, _jwt_secret(), algorithm=ALGORITHM)


def _decode_access_token(token: str) -> Dict[str, Any]:
    try:
        return jwt.decode(token, _jwt_secret(), algorithms=[ALGORITHM])
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid or expired token.")


def get_current_user(
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
) -> User:
    payload = _decode_access_token(token)
    user_id = payload.get("sub")
    if user_id is None:
        raise HTTPException(status_code=401, detail="Invalid token subject.")
    try:
        user_id_int = int(user_id)
    except (TypeError, ValueError):
        raise HTTPException(status_code=401, detail="Invalid token subject.")

    user = db.query(User).filter(User.id == user_id_int).first()
    if not user:
        raise HTTPException(status_code=401, detail="User not found.")
    if (user.role or "").lower() == "deleted":
        raise HTTPException(status_code=401, detail="User account is deactivated.")

    now = datetime.now(timezone.utc)
    if user.locked_until and user.locked_until > now:
        raise HTTPException(status_code=423, detail="Account temporarily locked.")
    return user


def require_admin(user: User = Depends(get_current_user)) -> User:
    if (user.role or "").lower() not in {"admin", "owner"}:
        raise HTTPException(status_code=403, detail="Admin role required.")
    return user
