"""Run account changes in a transaction-local schema, never against real users."""
from contextlib import nullcontext
import os
from pathlib import Path
import unittest
from unittest.mock import patch
from uuid import uuid4

import psycopg
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import accounts, administration
from app.services import database


@unittest.skipUnless(os.getenv("TEST_CATALOG_DB") == "1", "Requires local PostgreSQL")
class AdministrationTests(unittest.TestCase):
    def setUp(self):
        db = self.enterContext(psycopg.connect(**database.pool.kwargs))
        self.enterContext(db.transaction(force_rollback=True))
        schema = "test_admin_" + uuid4().hex
        db.execute(f"CREATE SCHEMA {schema}")
        db.execute(f"SET LOCAL search_path TO {schema}")
        db.execute(database.SCHEMA, prepare=False)
        db.execute(Path("app/ingestion/document_catalog.sql").read_text(encoding="utf8"), prepare=False)
        self.enterContext(patch.object(database.pool, "connection", return_value=nullcontext(db)))
        app = FastAPI()
        app.include_router(accounts.router)
        app.include_router(administration.router)
        self.client = self.enterContext(TestClient(app))
        self.actor, self.target = uuid4(), uuid4()
        self.creds = {"username": "testmember", "password": uuid4().hex}
        db.execute("""INSERT INTO users(id,username,password_hash,role_name)
                      VALUES (%s,'testadmin','unused','admin'),(%s,'testmember',%s,'member')""",
                   (self.actor, self.target, accounts.hasher.hash(self.creds["password"])))
        self.admin = self.auth(accounts.issue(db, {"id": self.actor, "username": "testadmin"}))
        self.member = self.auth(accounts.issue(db, {"id": self.target, "username": "testmember"}))
        self.path = f"/admin/users/{self.target}"
        self.edit = dict(role_name="editor", is_active=True, previous_role="member", previous_active=True)

    @staticmethod
    def auth(data):
        return {"Authorization": "Bearer " + data["token"]}

    def test_boundaries(self):
        c = self.client
        self.assertEqual(c.get("/admin/users").status_code, 401)
        for action in [c.get("/admin/users", headers=self.member),
                       c.put(self.path, headers=self.member, json=self.edit),
                       c.get(self.path + "/sessions", headers=self.member),
                       c.delete(self.path + "/sessions", headers=self.member),
                       c.put(f"/admin/users/{self.actor}", headers=self.admin, json=self.edit)]:
            self.assertEqual(action.status_code, 403)
        invalid = dict(self.edit, role_name="made-up")
        self.assertEqual(c.put(self.path, headers=self.admin, json=invalid).status_code, 422)
        directory = c.get("/admin/users", headers=self.admin).json()
        self.assertEqual(len(directory["accounts"]), 2)
        self.assertNotIn("password_hash", str(directory))
        self.assertEqual(len(directory["roles"]), 5)

    def test_role_and_status(self):
        c = self.client
        c.post("/auth/ticket", headers=self.member).raise_for_status()
        self.assertEqual(c.put(self.path, headers=self.admin, json=self.edit).json()["revoked"], 1)
        self.assertEqual(c.put(self.path, headers=self.admin, json=self.edit).status_code, 409)
        self.assertEqual(c.get("/conversations", headers=self.member).status_code, 401)
        new = self.auth(c.post("/auth/login", json=self.creds).json())
        profile = c.get("/conversations", headers=new).json()
        self.assertEqual(profile["role_name"], "editor")
        self.assertNotIn("documents.publish", profile["permissions"])
        disable = dict(self.edit, previous_role="editor", is_active=False)
        c.put(self.path, headers=self.admin, json=disable).raise_for_status()
        self.assertEqual(c.get("/conversations", headers=new).status_code, 401)
        self.assertEqual(c.post("/auth/login", json=self.creds).status_code, 401)
        enable = dict(disable, previous_active=False, is_active=True)
        c.put(self.path, headers=self.admin, json=enable).raise_for_status()
        self.assertEqual(c.get("/conversations", headers=new).status_code, 401)
        self.assertEqual(c.post("/auth/login", json=self.creds).status_code, 200)

    def test_session_scope(self):
        path = self.path + "/sessions"
        c = self.client
        c.post("/auth/login", json=self.creds).raise_for_status()
        sessions = c.get(path, headers=self.admin).json()
        self.assertEqual(len(sessions), 2)
        self.assertEqual(set(sessions[0]), {"session_id", "expires_at"})
        for sid, count in [(uuid4(), 0), (sessions[0]["session_id"], 1)]:
            result = c.delete(path, headers=self.admin, params={"session_id": sid})
            self.assertEqual(result.json()["revoked"], count)
        self.assertEqual(c.delete(path, headers=self.admin).json()["revoked"], 1)
        self.assertEqual(c.get(path, headers=self.admin).json(), [])

    def test_membership(self):
        c = self.client
        self.assertEqual(c.post("/admin/departments", headers=self.member, json={"name":"HR"}).status_code, 403)
        dep = c.post("/admin/departments", headers=self.admin, json={"name":"HR"}).json()["id"]
        self.assertEqual(c.post("/admin/departments", headers=self.admin, json={"name":" hr "}).status_code, 409)
        edit = dict(self.edit, role_name="manager", departments=[dep], previous_departments=[])
        self.assertEqual(c.put(self.path, headers=self.admin, json=edit).json()["revoked"], 1)
        login = self.auth(c.post("/auth/login", json=self.creds).json())
        self.assertEqual(c.get("/conversations", headers=login).json()["departments"], ["HR"])
        edit.update(previous_role="manager", departments=[])
        self.assertEqual(c.put(self.path, headers=self.admin, json=edit).status_code, 409)
        edit.update(previous_departments=[dep])
        self.assertEqual(c.put(self.path, headers=self.admin, json=edit).json()["revoked"], 1)
        self.assertEqual(c.get("/conversations", headers=login).status_code, 401)
