"""Exercise invitation routes with real PostgreSQL grants in a rolled-back schema."""
from contextlib import nullcontext
import os
from pathlib import Path
import unittest
from unittest.mock import patch
from uuid import uuid4

import psycopg
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import invitations
from app.services import audit, database


@unittest.skipUnless(os.getenv("TEST_CATALOG_DB") == "1", "Requires local PostgreSQL")
class InvitationTests(unittest.TestCase):
    path = "/admin/invitations"

    def setUp(self):
        self.config = self.enterContext(patch.object(invitations.invitation_mail, "settings",
                                                    return_value=("https://example.org", "sender", "secret")))
        self.mail = self.enterContext(patch.object(invitations.invitation_mail, "send", return_value="sent"))
        db = self.db = self.enterContext(psycopg.connect(**database.pool.kwargs))
        self.enterContext(db.transaction(force_rollback=True))
        schema = "test_invite_" + uuid4().hex
        db.execute(f"CREATE SCHEMA {schema}")
        db.execute(f"SET LOCAL search_path TO {schema}")
        db.execute(database.SCHEMA, prepare=False)
        for path in ("app/ingestion/document_catalog.sql", "app/services/identities.sql"):
            db.execute(Path(path).read_text(encoding="utf8"), prepare=False)
        self.enterContext(patch.object(database.pool, "connection", return_value=nullcontext(db)))
        self.actor = self.admin = uuid4()
        self.member = uuid4()
        db.execute("""INSERT INTO users(id,username,password_hash,role_name)
                   VALUES (%s,'admin','unused','admin'),(%s,'member','unused','member')""",
                   (self.admin, self.member))
        dept = db.execute("INSERT INTO departments(name) VALUES ('DevOps') RETURNING id").fetchone()
        self.data = dict(email="Demo@Example.org", role_name="editor", department_id=str(dept["id"]))

        def identity():
            audit.annotate(actor=self.actor)
            return self.actor

        app = FastAPI()
        app.add_middleware(audit.AuditMiddleware)
        app.include_router(invitations.routes(identity))
        self.c = self.enterContext(TestClient(app))

    def create(self):
        result = self.c.post(self.path, json=self.data)
        self.assertEqual(result.status_code, 201, result.text)
        return self.path + "/" + result.json()["id"]

    def test_missing_settings_preserve_pending(self):
        path = self.create()
        self.config.side_effect = ValueError("Missing settings")
        self.assertEqual(self.c.post(path+"/reissue", json={}).status_code, 409)
        self.assertEqual(self.c.get(self.path).json()["invitations"][0]["status"], "pending")
        self.mail.assert_called_once()

    def test_lifecycle(self):
        first = self.create()
        duplicate = self.c.post(self.path, json=dict(self.data, email="demo@example.org"))
        self.assertEqual(duplicate.status_code, 409)
        self.assertEqual(self.c.post(first + "/revoke").status_code, 200)
        self.assertEqual(self.c.post(first + "/revoke").status_code, 409)
        new = self.c.post(first + "/reissue", json={"expires_in_hours": 12})
        self.assertEqual(new.status_code, 201)
        self.assertEqual(self.c.post(first + "/reissue", json={}).status_code, 409)
        page = self.c.get(self.path + "?limit=1")
        self.assertIn("no-store", page.headers["cache-control"])
        self.assertTrue(page.json()["has_more"])
        item = page.json()["invitations"][0]
        self.assertEqual((item["status"], item["department"], item["role_name"]),
                         ("pending", "DevOps", "editor"))
        events = self.db.execute("SELECT * FROM audit_events").fetchall()
        self.assertIn("invitation.reissue", {e["action"] for e in events})
        self.assertNotIn("demo@example.org", str(events).lower())

    def test_delivery_failure_and_retry(self):
        self.mail.side_effect = ConnectionError()
        path = self.create()
        row = self.db.execute("SELECT token_hash, delivery FROM invitation_delivery").fetchone()
        self.assertEqual(row, {"delivery": "failed", "token_hash": None})
        self.mail.side_effect = None
        self.assertEqual(self.c.post(path+"/reissue", json={}).json()["delivery"], "sent")
        self.assertNotIn("token_hash", self.c.get(self.path).text)

    def test_expired_and_accepted(self):
        self.create()
        self.db.execute("""UPDATE user_invitations SET created_at=now()-interval '2 days',
                         expires_at=now()-interval '1 day'""")
        latest = self.create()
        self.assertEqual(len(self.c.get(self.path + "?status=expired").json()["invitations"]), 1)
        self.db.execute("""UPDATE user_invitations SET accepted_by=%s,accepted_at=clock_timestamp()
                        WHERE revoked_at IS NULL""", (self.member,))
        self.assertEqual(self.c.post(latest + "/reissue", json={}).status_code, 409)
        self.assertEqual(self.c.post(latest + "/revoke").status_code, 409)

    def test_permission(self):
        url = self.create()
        self.actor = self.member
        self.assertEqual(self.c.get(self.path).status_code, 403)
        self.assertEqual(self.c.post(self.path, json=self.data).status_code, 403)
        self.assertEqual(self.c.post(url + "/reissue", json={}).status_code, 403)
        self.assertEqual(self.c.post(url + "/revoke").status_code, 403)

    def test_validation_and_linked_identity(self):
        for extra in (dict(email="bad"), dict(email="x@bad..org"), dict(role_name="unknown"),
                      dict(department_id=str(uuid4())), dict(expires_in_hours=0), dict(expires_in_hours=721)):
            self.assertEqual(self.c.post(self.path, json=dict(self.data, **extra)).status_code, 422)
        self.db.execute("""INSERT INTO user_identities(user_id,provider,provider_user_id,email)
                         VALUES (%s,'google','subject',%s)""", (self.member, self.data["email"]))
        self.assertEqual(self.c.post(self.path, json=self.data).status_code, 409)
