"""Create a new local administrator. Existing accounts can never be promoted here."""
import sys
from getpass import getpass
from uuid import uuid4

import psycopg
from argon2 import PasswordHasher

from app.services.database import pool


def main():
    password = getpass("New admin password: ") if sys.stdin.isatty() else sys.stdin.readline().strip()
    if not 12 <= len(password) <= 256:
        raise SystemExit("Use 12 to 256 characters.")
    with psycopg.connect(**pool.kwargs) as db, db.transaction():
        row = db.execute("""INSERT INTO users(id,username,password_hash,role_name)
            VALUES (%s,'admin',%s,'admin') ON CONFLICT DO NOTHING RETURNING id""",
            (uuid4(), PasswordHasher().hash(password))).fetchone()
        if not row:
            raise SystemExit("An account named admin already exists. No changes made.")
    print("Created admin.")


if __name__ == "__main__":
    main()
