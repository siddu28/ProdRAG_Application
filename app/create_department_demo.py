"""One-time local demo setup. Run explicitly after starting the Phase 3 API."""
import secrets
from uuid import uuid4

import psycopg
from argon2 import PasswordHasher

from app.services.database import pool


def main():
    hasher = PasswordHasher()
    credentials = []
    with psycopg.connect(**pool.kwargs) as db, db.transaction():
        for name in ("HR", "Engineering", "Finance", "DevOps"):
            db.execute("INSERT INTO departments(name) VALUES (%s) ON CONFLICT DO NOTHING", (name,))
            group = db.execute("SELECT id FROM departments WHERE lower(name)=lower(%s)", (name,)).fetchone()
            for role in ("manager", "member"):
                username = f"{name.lower()}_{role}"
                password = secrets.token_urlsafe(12)
                user = db.execute("""INSERT INTO users(id,username,password_hash,role_name)
                                   VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id""",
                                  (uuid4(), username, hasher.hash(password), role)).fetchone()
                if not user:
                    print(f"Skipped existing account {username}")
                    continue
                db.execute("INSERT INTO department_members(user_id,department_id) VALUES (%s,%s)",
                           (user["id"], group["id"]))
                credentials.append((username, password))
    for username, password in credentials:
        print(username, password)


if __name__ == "__main__":
    main()
