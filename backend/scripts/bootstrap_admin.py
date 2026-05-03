from __future__ import annotations

import argparse
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.auth import hash_password
from app.database import SessionLocal
from app.models.company import Company
from app.models.user import User


def main() -> None:
    parser = argparse.ArgumentParser(description="Bootstrap an admin company/user for local testing.")
    parser.add_argument("--company", default="Resilytics Demo")
    parser.add_argument("--email", required=True)
    parser.add_argument("--password", required=True)
    parser.add_argument("--role", default="admin")
    parser.add_argument("--reset-password", action="store_true")
    args = parser.parse_args()
    if len(args.password or "") < 12:
        raise SystemExit("--password must be at least 12 characters.")

    db = SessionLocal()
    try:
        company = db.query(Company).filter(Company.name == args.company).first()
        if company is None:
            company = Company(name=args.company)
            db.add(company)
            db.commit()
            db.refresh(company)

        user = db.query(User).filter(User.email == args.email).first()
        if user is None:
            user = User(
                email=args.email,
                password_hash=hash_password(args.password),
                company_id=company.id,
                role=args.role,
            )
            db.add(user)
            db.commit()
            print(
                f"[bootstrap-admin] created company_id={company.id} user_id={user.id} "
                f"email={args.email}"
            )
            return

        changed = False
        if args.reset_password:
            user.password_hash = hash_password(args.password)
            changed = True
        if user.company_id != company.id:
            user.company_id = company.id
            changed = True
        if (user.role or "").lower() != args.role.lower():
            user.role = args.role
            changed = True
        if changed:
            db.commit()
            print(
                f"[bootstrap-admin] updated user_id={user.id} email={args.email} "
                f"company_id={company.id}"
            )
        else:
            print(f"[bootstrap-admin] already exists email={args.email} company_id={company.id}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
