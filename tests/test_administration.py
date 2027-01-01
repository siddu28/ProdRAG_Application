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
from app.services import database, audit


@unittest.skipUnless(os.getenv("TEST_CATALOG_DB") == "1", "Requires local PostgreSQL")
class AdministrationTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(accounts.limits, "reserve", return_value=("test", [])))
        db = self.enterContext(psycopg.connect(**database.pool.kwargs))
        self.enterContext(db.transaction(force_rollback=True))
        schema = "test_admin_" + uuid4().hex
        db.execute(f"CREATE SCHEMA {schema}")
        db.execute(f"SET LOCAL search_path TO {schema}")
        db.execute(database.SCHEMA, prepare=False)
        db.execute(Path("app/ingestion/document_catalog.sql").read_text(encoding="utf8"), prepare=False)
        self.enterContext(patch.object(database.pool, "connection", return_value=nullcontext(db)))
        self.db = db
        app = FastAPI()
        app.add_middleware(audit.AuditMiddleware)
        app.include_router(audit.routes(accounts.current_user))
        from app import memories
        from app.ingestion import uploads
        app.include_router(memories.router)
        app.include_router(uploads.router)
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

    def test_password_rotation(self):
        c = self.client
        previous = self.creds["password"]
        other = self.auth(c.post("/auth/login", json=self.creds).json())
        ticket = c.post("/auth/ticket", headers=other).json()["ticket"]
        fresh = uuid4().hex
        def change(current, new):
            return c.post("/auth/password", headers=self.member,
                          json={"current_password": current, "new_password": new})
        self.assertEqual(change("incorrect", fresh).status_code, 403)
        self.assertEqual(change(previous, previous).status_code, 422)
        self.assertEqual(change(previous, "short").status_code, 422)
        self.assertEqual(c.get("/conversations", headers=other).status_code, 200)
        result = change(previous, fresh)
        self.assertEqual(result.status_code, 200)
        self.assertIn("no-store", result.headers["cache-control"])
        for old in (self.member, other):
            self.assertEqual(c.get("/conversations", headers=old).status_code, 401)
        self.assertEqual(c.post("/auth/browser", data={"ticket": ticket},
                                headers={"Origin": "http://localhost:8501"}).status_code, 401)
        self.assertEqual(c.get("/conversations", headers=self.auth(result.json())).status_code, 200)
        self.assertEqual(c.post("/auth/login", json=self.creds).status_code, 401)
        self.assertEqual(c.post("/auth/login", json=dict(self.creds, password=fresh)).status_code, 200)
        events = self.db.execute("SELECT * FROM audit_events WHERE action='account.password_change'").fetchall()
        self.assertEqual(len(events), 4)
        for secret in (previous, fresh, result.json()["token"]):
            self.assertNotIn(secret, str(events))

    def test_auth_policy(self):
        c = self.client
        bad = c.post("/auth/register", json={"username":"example","password":"short-secret"})
        self.assertEqual(bad.status_code, 422)
        self.assertNotIn("short-secret", bad.text)
        with patch.object(accounts.runtime,"REGISTRATION_OPEN",False):
            self.assertEqual(c.post("/auth/register", json=self.creds).status_code, 403)
        with patch.object(accounts.runtime,"PRODUCTION",True):
            self.assertEqual(c.get("/conversations", headers=self.member).status_code, 401)
            signed = self.auth(c.post("/auth/login",json=self.creds).json())
            self.assertEqual(c.post("/auth/ticket", headers=signed).status_code, 403)
            self.db.execute("UPDATE users SET password_hash=%s WHERE id=%s",
                            (accounts.hasher.hash("legacy"), self.target))
            self.assertEqual(c.post("/auth/login", json=dict(self.creds,password="legacy")).status_code,403)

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

    def test_audit_authorization_and_minimization(self):
        c = self.client
        self.assertEqual(c.get("/admin/audit", headers=self.member).status_code, 403)
        self.assertEqual(c.get("/admin/users", headers=self.member).status_code, 403)
        self.assertEqual(c.get("/admin/users").status_code, 401)
        c.put(self.path, headers=self.admin, json=self.edit).raise_for_status()
        c.post("/auth/login", json=self.creds).raise_for_status()
        result = c.get("/admin/audit", headers=self.admin)
        result.raise_for_status()
        self.assertNotIn(self.creds["password"], result.text)
        self.assertNotIn(self.admin["Authorization"], result.text)
        events = result.json()["events"]
        update = next(e for e in events if e["action"] == "account.update")
        self.assertEqual(update["actor_id"], str(self.actor))
        self.assertEqual(update["resource_id"], str(self.target))
        self.assertEqual(update["details"]["new_role"], "editor")
        narrow = c.get("/admin/audit", headers=self.admin, params={
            "actor":str(self.target), "outcome":"denied", "action":"users.list"}).json()
        self.assertEqual(len(narrow["events"]), 1)
        page = c.get("/admin/audit?limit=1", headers=self.admin).json()
        self.assertTrue(page["more"])
        item = page["events"][0]["id"]
        older = c.get("/admin/audit", headers=self.admin, params={"before":item}).json()
        self.assertTrue(all(e["id"] < item for e in older["events"]))

    def test_revocation_hides_answers_and_saved_experiences(self):
        from app.services import freshness, answer_cache
        from app.config import settings
        from psycopg.types.json import Jsonb
        db, c = self.db, self.client
        thread, doc, version = uuid4(), uuid4(), uuid4()
        db.execute("INSERT INTO conversations(id,user_id) VALUES (%s,%s)", (thread, self.target))
        db.execute("""INSERT INTO document_catalog(document_id,owner_id,source_group,filename,visibility)
                      VALUES(%s,%s,'uploads','restricted.txt','everyone')""", (doc, self.actor))
        db.execute("""INSERT INTO document_versions(version_id,document_id,version_number,content_hash,
                      raw_key,chunks,profile,status) VALUES(%s,%s,1,%s,'sample',1,%s,'active')""",
                   (version, doc, 'a'*64, settings.PROFILE))
        stamp, meta = freshness.snapshot(db,self.target)
        self.assertEqual(freshness.document_scope(meta), [str(doc)])
        body = "sensitive test value"
        for metadata in ({"_document_scope":[str(doc)],"source_snapshot":stamp,"sources":[body],
                          "reference_note":body, "cache":"exact"},
                         {"sources":[body], "source_snapshot":stamp},
                         {"status":"Saved experiences", "_document_scope":[str(doc)]}):
            database.record(db,thread,"Question?",dict(answer=body,**metadata))
        db.execute("""INSERT INTO user_memories(id,user_id,kind,body,source_snapshot)
                      VALUES (%s,%s,'episode',%s,%s),(%s,%s,'preference','Short answers',null)""",
                   (uuid4(),self.target,body,stamp,uuid4(),self.target))
        path = f"/conversations/{thread}"
        before = c.get(path,headers=self.member)
        self.assertIn(body, before.text)
        self.assertIn(body,c.get("/memories",headers=self.member).text)
        db.execute("UPDATE document_catalog SET access_until=now() WHERE document_id=%s", (doc,))
        after = c.get(path,headers=self.member)
        after.raise_for_status()
        self.assertNotIn(body,after.text)
        self.assertIn("Question?", after.text)
        self.assertEqual(sum(m.get("status")=="Restricted" for m in after.json()),3)
        profile = c.get("/memories",headers=self.member)
        self.assertNotIn(body,profile.text)
        self.assertIn("Short answers",profile.text)
        mid = before.json()[1]["id"]
        self.assertEqual(c.post(f"/memories/episodes/{mid}",headers=self.member).status_code,403)
        new, _ = freshness.snapshot(db,self.target)
        self.assertNotEqual(answer_cache.tag((self.target,thread,stamp)), answer_cache.tag((self.target,thread,new)))
        self.assertNotEqual(answer_cache.key((self.target,thread,stamp),"test"),answer_cache.key((self.target,thread,new),"test"))
        self.assertEqual(c.get(path,headers=self.admin).status_code,404)
        event = c.get("/admin/audit?action=history.read&outcome=allowed",headers=self.admin).json()
        self.assertEqual(event["events"][0]["details"]["hidden_answers"],3)
        self.assertNotIn(body,str(event))
