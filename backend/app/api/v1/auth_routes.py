import hmac
import os
import re
from datetime import datetime, timedelta, timezone

from pydantic import BaseModel, Field, field_validator
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session

from app.auth import (
    create_access_token,
    get_current_user,
    hash_password,
    is_password_hash,
    password_needs_rehash,
    require_admin,
    verify_password,
)
from app.database import get_db
from app.models.company import Company
from app.models.user import User
from app.security_controls import get_client_ip, security_controls
from app.services.audit_service import write_audit_event

router = APIRouter(prefix="/auth", tags=["Auth"])
MAX_FAILED_LOGIN_ATTEMPTS = int(os.getenv("MAX_FAILED_LOGIN_ATTEMPTS", "5"))
LOCKOUT_MINUTES = int(os.getenv("LOCKOUT_MINUTES", "15"))


class LoginRequest(BaseModel):
    email: str
    password: str


class SetupRequest(BaseModel):
    email: str
    password: str = Field(min_length=12)
    company_name: str = Field(default="Resilytics", min_length=1)


def _check_password_strength(v: str) -> str:
    if not re.search(r"[A-Z]", v):
        raise ValueError("Password must contain at least one uppercase letter.")
    if not re.search(r"\d", v):
        raise ValueError("Password must contain at least one number.")
    return v


class RegisterRequest(BaseModel):
    full_name: str = Field(min_length=1, max_length=120)
    email: str
    password: str = Field(min_length=8)
    company_name: str = Field(min_length=2, max_length=120)
    company_size: str | None = None

    @field_validator("password")
    @classmethod
    def password_strength(cls, v: str) -> str:
        return _check_password_strength(v)

    @field_validator("email")
    @classmethod
    def email_format(cls, v: str) -> str:
        v = v.strip().lower()
        if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", v):
            raise ValueError("Enter a valid email address.")
        return v


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str = Field(min_length=8)

    @field_validator("new_password")
    @classmethod
    def password_strength(cls, v: str) -> str:
        return _check_password_strength(v)


class AdminResetPasswordRequest(BaseModel):
    user_id: int
    new_password: str = Field(min_length=8)

    @field_validator("new_password")
    @classmethod
    def password_strength(cls, v: str) -> str:
        return _check_password_strength(v)


def _demo_mode_enabled() -> bool:
    return os.getenv("DEMO_MODE", "false").strip().lower() == "true"


def _demo_user_email() -> str:
    return os.getenv("DEMO_USER_EMAIL", "admin@resilytics.local").strip().lower()


def _issue_token(db: Session, email: str, password: str, request: Request):
    now = datetime.now(timezone.utc)
    email = (email or "").strip().lower()
    client_ip = get_client_ip(request, trusted_proxy_cidrs=security_controls.trusted_proxy_cidrs)
    request_id = request.headers.get("x-request-id")

    user = db.query(User).filter(User.email == email).first()
    if not user:
        write_audit_event(
            db,
            event_type="auth_login_failed",
            severity="warning",
            company_id=None,
            user_id=None,
            ip_address=client_ip,
            request_id=request_id,
            metadata={"reason": "unknown_user", "email": email},
        )
        db.commit()
        raise HTTPException(status_code=401, detail="Invalid credentials.")

    if user.locked_until and user.locked_until > now:
        remaining = int((user.locked_until - now).total_seconds())
        write_audit_event(
            db,
            event_type="auth_login_blocked_lockout",
            severity="warning",
            company_id=user.company_id,
            user_id=user.id,
            ip_address=client_ip,
            request_id=request_id,
            metadata={"retry_after_seconds": max(0, remaining)},
        )
        db.commit()
        raise HTTPException(
            status_code=423,
            detail=f"Account temporarily locked. Retry after {max(0, remaining)} seconds.",
        )

    verified = False
    if is_password_hash(user.password_hash):
        verified = verify_password(password, user.password_hash)
        if verified and password_needs_rehash(user.password_hash):
            user.password_hash = hash_password(password)
    else:
        # Controlled legacy path: accept once, then upgrade to strong hash immediately.
        verified = hmac.compare_digest(password, user.password_hash or "")
        if verified:
            user.password_hash = hash_password(password)

    if not verified:
        attempts = int(user.failed_login_attempts or 0) + 1
        user.failed_login_attempts = attempts
        user.last_failed_login_at = now
        if attempts >= MAX_FAILED_LOGIN_ATTEMPTS:
            user.locked_until = now + timedelta(minutes=max(1, LOCKOUT_MINUTES))
            user.failed_login_attempts = 0
        write_audit_event(
            db,
            event_type="auth_login_failed",
            severity="warning",
            company_id=user.company_id,
            user_id=user.id,
            ip_address=client_ip,
            request_id=request_id,
            metadata={"reason": "invalid_password"},
        )
        db.commit()
        raise HTTPException(status_code=401, detail="Invalid credentials.")

    user.failed_login_attempts = 0
    user.locked_until = None
    user.last_login_at = now

    write_audit_event(
        db,
        event_type="auth_login_success",
        company_id=user.company_id,
        user_id=user.id,
        ip_address=client_ip,
        request_id=request_id,
    )
    db.commit()

    token = create_access_token(
        {
            "sub": str(user.id),
            "role": user.role,
            "company_id": user.company_id,
        }
    )
    return {"access_token": token, "token_type": "bearer"}


def _issue_demo_token(db: Session, request: Request):
    if not _demo_mode_enabled():
        raise HTTPException(status_code=404, detail="Not found.")

    client_ip = get_client_ip(request, trusted_proxy_cidrs=security_controls.trusted_proxy_cidrs)
    request_id = request.headers.get("x-request-id")
    demo_user_email = _demo_user_email()
    user = db.query(User).filter(User.email == demo_user_email).first()
    if not user:
        write_audit_event(
            db,
            event_type="auth_demo_login_failed",
            severity="warning",
            company_id=None,
            user_id=None,
            ip_address=client_ip,
            request_id=request_id,
            metadata={"reason": "demo_user_missing", "email": demo_user_email},
        )
        db.commit()
        raise HTTPException(status_code=503, detail="Demo workspace is unavailable.")

    write_audit_event(
        db,
        event_type="auth_demo_login_success",
        company_id=user.company_id,
        user_id=user.id,
        ip_address=client_ip,
        request_id=request_id,
        metadata={"demo_mode": True},
    )
    db.commit()

    token = create_access_token(
        {
            "sub": str(user.id),
            "role": user.role,
            "company_id": user.company_id,
        }
    )
    return {"access_token": token, "token_type": "bearer"}


@router.post("/login")
def login(
    request: Request,
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
):
    # OAuth2Password flow uses "username" field; in this API it is user email.
    return _issue_token(db=db, email=form_data.username, password=form_data.password, request=request)


@router.post("/login-json")
def login_json(
    request: Request,
    payload: LoginRequest,
    db: Session = Depends(get_db),
):
    # Backward-compatible JSON login for non-Swagger clients.
    return _issue_token(db=db, email=payload.email, password=payload.password, request=request)


@router.post("/demo-login")
def demo_login(
    request: Request,
    db: Session = Depends(get_db),
):
    return _issue_demo_token(db=db, request=request)


@router.post("/register", status_code=201)
def register(
    payload: RegisterRequest,
    db: Session = Depends(get_db),
):
    """
    Self-service registration. Creates a new company and its first admin user.

    - email must be unique across all users
    - password: minimum 8 chars, at least 1 uppercase letter, at least 1 number
    - Returns a JWT token immediately (auto-login after registration)
    """
    email = payload.email  # already normalised by validator

    if db.query(User).filter(User.email == email).first():
        raise HTTPException(status_code=409, detail="An account with this email already exists.")

    company = Company(name=payload.company_name.strip())
    db.add(company)
    db.flush()

    user = User(
        email=email,
        full_name=payload.full_name.strip(),
        password_hash=hash_password(payload.password),
        company_id=company.id,
        role="admin",
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    token = create_access_token(
        {
            "sub": str(user.id),
            "role": user.role,
            "company_id": user.company_id,
        }
    )
    return {
        "access_token": token,
        "token_type": "bearer",
        "user_id": user.id,
        "email": user.email,
        "full_name": user.full_name,
        "company_id": user.company_id,
        "role": user.role,
    }


@router.get("/me")
def me(current_user: User = Depends(get_current_user)):
    return {
        "id": current_user.id,
        "email": current_user.email,
        "full_name": current_user.full_name,
        "company_id": current_user.company_id,
        "role": current_user.role,
    }


# ------------------------------------------------------------------
# Password reset — no email infrastructure yet, so recovery is:
#   1. self-service change-password (requires current password), or
#   2. admin-triggered reset for a teammate in the same company
# ------------------------------------------------------------------

@router.post("/change-password")
def change_password(
    request: Request,
    payload: ChangePasswordRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Self-service password change. Requires the caller's current password."""
    client_ip = get_client_ip(request, trusted_proxy_cidrs=security_controls.trusted_proxy_cidrs)
    request_id = request.headers.get("x-request-id")

    if not verify_password(payload.current_password, current_user.password_hash):
        write_audit_event(
            db,
            event_type="auth_change_password_failed",
            severity="warning",
            company_id=current_user.company_id,
            user_id=current_user.id,
            ip_address=client_ip,
            request_id=request_id,
            metadata={"reason": "invalid_current_password"},
        )
        db.commit()
        raise HTTPException(status_code=401, detail="Current password is incorrect.")

    current_user.password_hash = hash_password(payload.new_password)
    current_user.failed_login_attempts = 0
    current_user.locked_until = None
    write_audit_event(
        db,
        event_type="auth_change_password_success",
        company_id=current_user.company_id,
        user_id=current_user.id,
        ip_address=client_ip,
        request_id=request_id,
    )
    db.commit()
    return {"message": "Password updated. Existing sessions remain valid until they expire."}


@router.post("/admin/reset-password")
def admin_reset_password(
    request: Request,
    payload: AdminResetPasswordRequest,
    db: Session = Depends(get_db),
    admin_user: User = Depends(require_admin),
):
    """Admin/owner resets a teammate's password within the same company."""
    target = db.query(User).filter(User.id == payload.user_id).first()
    if not target or target.company_id != admin_user.company_id:
        raise HTTPException(status_code=404, detail="User not found.")

    client_ip = get_client_ip(request, trusted_proxy_cidrs=security_controls.trusted_proxy_cidrs)
    request_id = request.headers.get("x-request-id")

    target.password_hash = hash_password(payload.new_password)
    target.failed_login_attempts = 0
    target.locked_until = None
    write_audit_event(
        db,
        event_type="auth_admin_reset_password",
        severity="warning",
        company_id=admin_user.company_id,
        user_id=admin_user.id,
        ip_address=client_ip,
        request_id=request_id,
        metadata={"target_user_id": target.id, "target_email": target.email},
    )
    db.commit()
    return {"message": f"Password reset for {target.email}. Existing sessions remain valid until they expire."}


# ------------------------------------------------------------------
# First-run setup — disabled automatically once any user exists
# ------------------------------------------------------------------

@router.post("/setup", status_code=201)
def setup(
    payload: SetupRequest,
    db: Session = Depends(get_db),
):
    """
    Create the very first admin user.

    This endpoint is only available when the database has zero users.
    It disables itself permanently after the first successful call —
    any subsequent call returns 404.

    Request body:
      email        — admin email address
      password     — minimum 12 characters
      company_name — workspace name (default: "Resilytics")
    """
    user_count = db.query(User).count()
    if user_count > 0:
        raise HTTPException(status_code=404, detail="Not found.")

    email = (payload.email or "").strip().lower()
    if not email:
        raise HTTPException(status_code=422, detail="email is required.")

    # Create company
    company = db.query(Company).filter(Company.name == payload.company_name).first()
    if company is None:
        company = Company(name=payload.company_name)
        db.add(company)
        db.flush()

    # Create admin user
    user = User(
        email=email,
        password_hash=hash_password(payload.password),
        company_id=company.id,
        role="admin",
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    token = create_access_token(
        {
            "sub": str(user.id),
            "role": user.role,
            "company_id": user.company_id,
        }
    )
    return {
        "access_token": token,
        "token_type": "bearer",
        "user_id": user.id,
        "email": user.email,
        "company_id": user.company_id,
        "role": user.role,
    }
