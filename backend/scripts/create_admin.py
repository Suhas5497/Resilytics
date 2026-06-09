import asyncio
import sys
import os

sys.path.insert(0, os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("ENVIRONMENT", "production")

async def main():
    from app.db.session import AsyncSessionLocal
    from app.core.security import get_password_hash
    from sqlalchemy import text

    async with AsyncSessionLocal() as db:
        # Check if admin already exists
        result = await db.execute(
            text("SELECT id FROM users WHERE email = 'admin@resilytics.in'")
        )
        if result.fetchone():
            print("Admin already exists. Done.")
            return

        # Check if company exists
        comp = await db.execute(
            text("SELECT id FROM companies WHERE name = 'Resilytics'")
        )
        company = comp.fetchone()

        if not company:
            await db.execute(text("""
                INSERT INTO companies (name, plan, created_at)
                VALUES ('Resilytics', 'enterprise', NOW())
            """))
            await db.commit()
            comp = await db.execute(
                text("SELECT id FROM companies WHERE name = 'Resilytics'")
            )
            company = comp.fetchone()

        company_id = company[0]
        hashed = get_password_hash("Admin@123456")

        await db.execute(text(f"""
            INSERT INTO users
            (email, full_name, hashed_password, role, company_id, created_at)
            VALUES (
                'admin@resilytics.in',
                'Admin User',
                '{hashed}',
                'admin',
                {company_id},
                NOW()
            )
        """))
        await db.commit()
        print("Admin created successfully!")
        print("Email: admin@resilytics.in")
        print("Password: Admin@123456")

if __name__ == "__main__":
    asyncio.run(main())
