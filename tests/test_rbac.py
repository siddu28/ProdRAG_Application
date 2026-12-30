"""PostgreSQL migration, grant enforcement and owner isolation, rolled back after each test."""
from contextlib import nullcontext
import os
from pathlib import Path
import unittest
from unittest.mock import patch
from uuid import uuid4

import psycopg
from fastapi import HTTPException

from app.services import database


@unittest.skipUnless(os.getenv("TEST_CATALOG_DB") == "1", "Requires local PostgreSQL")
class RoleTests(unittest.TestCase):
    def setUp(self):
        self.db = self.enterContext(psycopg.connect(**database.pool.kwargs))
        self.enterContext(self.db.transaction(force_rollback=True))
        schema = "test_roles_" + uuid4().hex
        self.db.execute(f"CREATE SCHEMA {schema}")
        self.db.execute(f"SET LOCAL search_path TO {schema}")
        self.db.execute("CREATE TABLE users(id uuid PRIMARY KEY, is_admin boolean DEFAULT false)")
        self.admin, self.member = uuid4(), uuid4()
        self.db.execute("INSERT INTO users VALUES (%s,true),(%s,false)", (self.admin, self.member))
        self.sql = Path("app/ingestion/document_catalog.sql").read_text(encoding="utf8")
        self.db.execute(self.sql, prepare=False)

    def test_migration_and_restart(self):
        db = self.db
        database.require_permission(db, self.admin, "users.manage")
        database.require_permission(db, self.member, "documents.publish")
        fresh = db.execute("INSERT INTO users(id) VALUES (gen_random_uuid()) RETURNING role_name").fetchone()
        self.assertEqual(fresh["role_name"], "member")
        db.execute("UPDATE users SET role_name='viewer' WHERE id=%s", (self.admin,))
        db.execute("DELETE FROM role_permissions WHERE role_name='member' AND permission='documents.upload'")
        db.execute(self.sql, prepare=False)
        for user, permission in [(self.admin, "documents.share"), (self.member, "documents.upload"),
                                 (self.member, "unknown"), (uuid4(), "chat.ask")]:
            with self.assertRaises(HTTPException) as error:
                database.require_permission(db, user, permission)
            self.assertEqual(error.exception.status_code, 403)

    def test_endpoint_checks(self):
        from app.ingestion import uploads
        db = self.db
        self.enterContext(patch.object(database.pool, "connection", return_value=nullcontext(db)))
        self.enterContext(patch.object(uploads.settings, "TOKEN_INDEX", True))
        for role in ("viewer", "editor", "member", "manager"):
            db.execute("UPDATE users SET role_name=%s WHERE id=%s", (role, self.member))
            database.require_permission(db, self.member, "chat.ask")
            database.require_permission(db, self.member, "documents.read")
            if role != "viewer":
                database.require_permission(db, self.member, "documents.revise")
            else:
                with self.assertRaises(HTTPException) as error:
                    uploads.upload(None, user=self.member)
                self.assertEqual(error.exception.status_code, 403)
            with self.assertRaises(HTTPException) as error:
                uploads.recipients(self.member)
            self.assertEqual(error.exception.status_code, 403)
            if role in ("viewer", "editor"):
                with self.assertRaises(HTTPException) as error:
                    uploads.publish_version(uuid4(), uuid4(), self.member)
                self.assertEqual(error.exception.status_code, 403)
                with self.assertRaises(HTTPException) as error:
                    uploads.set_authority(db, self.member, uuid4(), "primary")
                self.assertEqual(error.exception.status_code, 403)
            else:
                database.require_permission(db, self.member, "documents.publish")

    def test_share_requires_owner_and_current_grant(self):
        from app.ingestion import uploads
        self.enterContext(patch.object(uploads.settings, "TOKEN_INDEX", True))
        db = self.db
        doc = db.execute("""INSERT INTO document_catalog(owner_id,source_group,filename)
                            VALUES (%s,'uploads','sample') RETURNING document_id""", (self.member,)).fetchone()
        audience = uploads.Sharing(visibility="everyone")
        with self.assertRaises(HTTPException) as error:
            uploads.set_sharing(db, self.admin, doc["document_id"], audience)
        self.assertEqual(error.exception.status_code, 404)
        db.execute("UPDATE users SET role_name='admin' WHERE id=%s", (self.member,))
        uploads.set_sharing(db, self.member, doc["document_id"], audience)
        def visible():
            return db.execute("SELECT 1 FROM accessible_documents(%s)", (self.admin,)).fetchone()
        self.assertTrue(visible())
        db.execute("UPDATE users SET role_name='editor' WHERE id=%s", (self.member,))
        self.assertFalse(visible())
