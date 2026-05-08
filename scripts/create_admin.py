#!/usr/bin/env python3
"""
One-time admin seeder for Railway / Render deployments.

Usage:
  railway run python scripts/create_admin.py

Override defaults with env vars:
  ADMIN_EMAIL     (default: admin@resilytics.in)
  ADMIN_PASSWORD  (default: Admin@123456)
  COMPANY_NAME    (default: Resilytics)

Requires DATABASE_URL to be set in the environment.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

# Allow direct execution from repo root or scripts/ directory.
BACKEND_ROOT = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.auth import hash_password
from app.database import SessionLocal
from app.models.company import Company
from app.models.user import User  # noqa: F401 — ensures table is registered

ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", "admin@resilytics.in")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "Admin@123456")
COMPANY_NAME = os.getenv("COMPANY_NAME", "Resilytics")


def main() -> None:
    if not os.getenv("DATABASE_URL"):
        raise SystemExit(
            "ERROR: DATABASE_URL is not set.\n"
            "On Railway: railway run python scripts/create_admin.py\n"
            "Locally:    DATABASE_URL=postgresql://... python scripts/create_admin.py"
        )

    db = SessionLocal()
    try:
        # Create or find company
        company = db.query(Company).filter(Company.name == COMPANY_NAME).first()
        if company is None:
            company = Company(name=COMPANY_NAME)
            db.add(company)
            db.flush()
            print(f"  company created: id={company.id} name={COMPANY_NAME!r}")
        else:
            print(f"  company exists:  id={company.id} name={COMPANY_NAME!r}")

        # Create or update admin user
        user = db.query(User).filter(User.email == ADMIN_EMAIL).first()
        if user is None:
            user = User(
                email=ADMIN_EMAIL,
                password_hash=hash_password(ADMIN_PASSWORD),
                company_id=company.id,
                role="admin",
            )
            db.add(user)
            db.commit()
            print(f"  user created:    id={user.id} email={ADMIN_EMAIL!r} role=admin")
        else:
            user.company_id = company.id
            user.role = "admin"
            user.password_hash = hash_password(ADMIN_PASSWORD)
            db.commit()
            print(f"  user updated:    id={user.id} email={ADMIN_EMAIL!r} role=admin (password reset)")

        print()
        print("Done. Log in at POST /api/v1/auth/login-json")
        print(f'  {{"email": "{ADMIN_EMAIL}", "password": "{ADMIN_PASSWORD}"}}')
    finally:
        db.close()


if __name__ == "__main__":
    main()
