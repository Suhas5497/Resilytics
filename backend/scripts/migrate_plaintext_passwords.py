from __future__ import annotations

from app.auth import hash_password, is_password_hash
from app.database import SessionLocal
from app.models.user import User


def main() -> None:
    db = SessionLocal()
    try:
        users = db.query(User).all()
        migrated = 0
        already_secure = 0

        for user in users:
            current = user.password_hash or ""
            if is_password_hash(current):
                already_secure += 1
                continue

            # Legacy plaintext value is re-hashed using current policy.
            user.password_hash = hash_password(current)
            migrated += 1

        if migrated > 0:
            db.commit()

        print(
            f"[password-migration] total={len(users)} migrated={migrated} "
            f"already_secure={already_secure}"
        )
    finally:
        db.close()


if __name__ == "__main__":
    main()
