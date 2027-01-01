"""Local signatures, real Google token verifier and transaction-isolated PostgreSQL."""
from contextlib import nullcontext
import os
from pathlib import Path
import time
import unittest
from unittest.mock import patch
from uuid import uuid4

from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi import FastAPI
from fastapi.testclient import TestClient
from google.auth import crypt, jwt, exceptions
import psycopg

from app import accounts, google_login, runtime
from app.services import audit, database, limits


@unittest.skipUnless(os.getenv("TEST_CATALOG_DB") == "1", "Requires local PostgreSQL")
class GoogleTests(unittest.TestCase):
    client_id = "1234-test.apps.googleusercontent.com"
    email = "example@gmail.com"

    @classmethod
    def setUpClass(cls):
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cls.signer = crypt.RSASigner(key, "test")
        cls.public = key.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo)

    def setUp(self):
        db = self.db = self.enterContext(psycopg.connect(**database.pool.kwargs))
        self.enterContext(db.transaction(force_rollback=True))
        schema = "test_google_" + uuid4().hex
        db.execute(f"CREATE SCHEMA {schema}")
        db.execute(f"SET LOCAL search_path TO {schema}")
        db.execute(database.SCHEMA, prepare=False)
        for file in ("app/ingestion/document_catalog.sql", "app/services/identities.sql"):
            db.execute(Path(file).read_text(encoding="utf8"), prepare=False)
        self.enterContext(patch.object(database.pool, "connection", return_value=nullcontext(db)))
        self.enterContext(patch.object(limits, "reserve", return_value=("fixture", [])))
        self.enterContext(patch.object(runtime, "GOOGLE_CLIENT_ID", self.client_id))
        self.certs = self.enterContext(patch("google.oauth2.id_token._fetch_certs",
                                             return_value={"test": self.public}))
        self.admin = uuid4()
        self.password = uuid4().hex
        db.execute("""INSERT INTO users(id,username,password_hash,role_name)
                      VALUES (%s,'example',%s,'admin')""",
                   (self.admin, accounts.hasher.hash(self.password)))
        self.dept = db.execute("INSERT INTO departments(name) VALUES ('Finance') RETURNING id").fetchone()["id"]
        app = FastAPI()
        app.include_router(accounts.router)
        app.add_middleware(audit.AuditMiddleware)
        self.client = self.enterContext(TestClient(app, base_url="https://testserver"))

    def invite(self, email=None):
        self.secret = uuid4().hex + uuid4().hex[:11]
        row = self.db.execute("""INSERT INTO user_invitations(email,role_name,department_id,invited_by)
                           VALUES (%s,'editor',%s,%s) RETURNING id""", (email or self.email, self.dept, self.admin)).fetchone()
        self.db.execute("""INSERT INTO invitation_delivery(invitation_id,token_hash,delivery)
                         VALUES (%s,%s,'local')""",(row["id"], accounts.digest(self.secret)))

    def review(self, token):
        return self.client.post("/auth/google/review", json={"credential":token,"invitation":self.secret})

    def accept(self):
        return self.client.post("/auth/google/accept", json={"invitation": self.secret})

    def join(self, token):
        response = self.review(token)
        return self.accept() if response.is_success else response

    def test_email_and_confirmation_required(self):
        self.invite()
        self.assertEqual(self.login(self.token()).status_code, 403)
        self.assertEqual(self.accept().status_code, 401)
        self.assertEqual(self.review(self.token(email="other@gmail.com")).status_code, 403)
        self.assertEqual(self.review(self.token()).status_code, 200)
        self.assertEqual(self.db.execute("SELECT count(*) AS n FROM users").fetchone()["n"], 1)
        self.db.execute("UPDATE user_invitations SET revoked_at=now(),revoked_by=%s", (self.admin,))
        self.assertEqual(self.accept().status_code, 403)

    def test_confirmation_expiry_and_reuse(self):
        self.invite()
        self.assertEqual(self.review(self.token()).status_code, 200)
        self.db.execute("UPDATE invitation_delivery SET confirm_until=now()")
        self.assertEqual(self.accept().status_code, 403)
        self.assertEqual(self.review(self.token()).status_code, 200)
        proof = self.client.cookies.get(google_login.INVITE_COOKIE)
        self.assertEqual(self.accept().status_code, 200)
        self.client.cookies.set(google_login.INVITE_COOKIE, proof)
        self.assertEqual(self.accept().status_code, 403)
        self.assertEqual(self.review(self.token()).status_code, 403)

    def token(self, headers=None, **overrides):
        path = "/auth/google/link/challenge" if headers else "/auth/google/challenge"
        response = self.client.post(path, headers=headers)
        self.assertEqual(response.status_code, 200)
        self.assertIn("no-store", response.headers["cache-control"])
        self.assertIn("HttpOnly", response.headers["set-cookie"])
        now = int(time.time())
        claims = dict(aud=self.client_id, iss="https://accounts.google.com", sub="subject-1",
                      email=self.email, email_verified=True, nonce=response.json()["nonce"],
                      iat=now, exp=now + 300)
        claims.update(overrides)
        return jwt.encode(self.signer, claims).decode()

    def login(self, token):
        return self.client.post("/auth/google/login", json={"credential": token})

    def session(self, username="example"):
        result = self.client.post("/auth/login", json={"username": username, "password": self.password})
        self.assertEqual(result.status_code, 200)
        return {"Authorization": "Bearer " + result.json()["token"]}

    def link(self, headers, token, password=None):
        return self.client.post("/auth/google/link", headers=headers,
                                json={"credential": token, "current_password": password or self.password})

    def test_existing_account_link_and_unlink(self):
        self.db.execute("INSERT INTO department_members(user_id,department_id) VALUES (%s,%s)",
                        (self.admin, self.dept))
        self.db.execute("INSERT INTO conversations(id,user_id,title) VALUES (%s,%s,'Prior chat')",
                        (uuid4(), self.admin))
        self.db.execute("INSERT INTO user_memories(id,user_id,kind,body) VALUES (%s,%s,'fact','Example')",
                        (uuid4(), self.admin))
        headers = self.session()
        other = self.session()
        token = self.token(headers)
        linked = self.link(headers, token)
        self.assertEqual(linked.status_code, 200, linked.text)
        for previous in (headers, other):
            self.assertEqual(self.client.get("/auth/identities", headers=previous).status_code, 401)
        fresh = {"Authorization": "Bearer " + linked.json()["token"]}
        status = self.client.get("/auth/identities", headers=fresh)
        self.assertIn("no-store", status.headers["cache-control"])
        self.assertEqual(status.json()["google_email"], self.email)
        self.assertTrue(status.json()["has_password"])
        self.assertNotIn("subject-1", status.text)
        self.assertNotIn("password_hash", status.text)
        self.assertEqual(self.db.execute("SELECT user_id FROM user_identities").fetchone()["user_id"], self.admin)
        google = self.login(self.token())
        self.assertEqual(google.json()["username"], "example")
        via_google = {"Authorization": "Bearer " + google.json()["token"]}
        profile = self.client.get("/conversations", headers=via_google).json()
        self.assertEqual(profile["chats"][0]["title"], "Prior chat")
        self.assertEqual((profile["role_name"], profile["departments"]), ("admin", ["Finance"]))
        self.assertEqual(self.client.post("/auth/google/unlink", headers=fresh,
                                        json={"current_password": "wrong"}).status_code, 403)
        with patch.object(runtime, "GOOGLE_CLIENT_ID", None):
            removed = self.client.post("/auth/google/unlink", headers=fresh,
                                       json={"current_password": self.password})
        self.assertEqual(removed.status_code, 200)
        self.assertEqual(self.client.get("/conversations", headers=via_google).status_code, 401)
        replacement = {"Authorization": "Bearer " + removed.json()["token"]}
        self.assertIsNone(self.client.get("/auth/identities", headers=replacement).json()["google_email"])
        self.assertEqual(self.login(self.token()).status_code, 403)
        self.session()
        self.assertEqual(self.db.execute("SELECT user_id FROM user_memories").fetchone()["user_id"], self.admin)
        self.assertEqual(self.db.execute("SELECT count(*) AS n FROM users").fetchone()["n"], 1)
        events = self.db.execute("SELECT * FROM audit_events WHERE action IN "
                                 "('account.google_link','account.google_unlink')").fetchall()
        self.assertEqual(len(events), 3)
        for secret in (self.email, token, self.password, linked.json()["token"]):
            self.assertNotIn(secret, str(events))

    def test_session_and_purpose_binding(self):
        self.assertEqual(self.client.post("/auth/google/link/challenge").status_code, 401)
        self.assertEqual(self.client.get("/auth/identities").status_code, 401)
        headers = self.session()
        second = self.session()
        self.assertEqual(self.link(headers, self.token()).status_code, 401)
        token = self.token(headers)
        self.assertEqual(self.link(second, token).status_code, 401)
        self.assertEqual(self.login(token).status_code, 401)
        self.assertEqual(self.link(headers, token, "incorrect").status_code, 403)
        self.assertEqual(self.link(headers, token).status_code, 401)
        self.assertEqual(self.link(headers, self.token(headers, nonce="other")).status_code, 401)
        self.assertEqual(self.db.execute("SELECT count(*) AS n FROM user_identities").fetchone()["n"], 0)

    def test_google_only_cannot_remove_only_sign_in(self):
        self.invite()
        headers = {"Authorization": "Bearer " + self.join(self.token()).json()["token"]}
        self.assertFalse(self.client.get("/auth/identities", headers=headers).json()["has_password"])
        result = self.client.post("/auth/google/unlink", headers=headers,
                                  json={"current_password": self.password})
        self.assertEqual(result.status_code, 403)
        self.assertEqual(self.login(self.token()).status_code, 200)

    def test_duplicate_link_and_pending_invitation(self):
        headers = self.session()
        self.invite()
        self.assertEqual(self.link(headers, self.token(headers)).status_code, 409)
        self.assertEqual(self.db.execute("SELECT status FROM invitation_status").fetchone()["status"], "pending")
        self.assertEqual(self.join(self.token()).status_code, 200)
        self.assertEqual(self.link(headers, self.token(headers, email="other@gmail.com")).status_code, 409)
        self.assertEqual(self.link(headers, self.token(headers, sub="second")).status_code, 409)
        self.assertEqual(self.link(headers, self.token(headers, email="other@gmail.com", sub="second")).status_code, 200)
        headers = self.session()
        self.assertEqual(self.link(headers, self.token(headers, email="third@gmail.com", sub="third")).status_code, 409)
        self.assertEqual(self.db.execute("SELECT count(*) AS n FROM user_identities").fetchone()["n"], 2)

    def test_google_display_name_and_existing_invitation_fallback(self):
        self.invite()
        def profile(first=False, **claims):
            login = (self.join if first else self.login)(self.token(**claims)).json()
            headers = {"Authorization": "Bearer " + login["token"]}
            return self.client.get("/conversations", headers=headers).json()

        first = profile(first=True, name="  Jane   Doe  ")
        self.assertEqual(first["display_name"], "Jane Doe")
        self.assertEqual(profile()["display_name"], "Jane Doe")
        self.db.execute("UPDATE user_identities SET display_name=NULL, email='jane.doe+test@gmail.com'")
        self.assertEqual(profile()["display_name"], "Jane Doe")
        updated = profile(name="Jane Smith")
        self.assertEqual(updated["display_name"], "Jane Smith")
        self.assertEqual(updated["username"], first["username"])
        self.assertNotIn("email", updated)

    def test_session_and_password_isolation(self):
        self.invite()
        token = self.token()
        response = self.join(token)
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertNotEqual(result["username"], "example")
        headers = {"Authorization": "Bearer " + result["token"]}
        profile = self.client.get("/conversations", headers=headers).json()
        self.assertEqual((profile["departments"], profile["role_name"]), (["Finance"], "editor"))
        self.assertNotIn("users.manage", profile["permissions"])
        self.assertEqual(self.db.execute("SELECT status FROM invitation_status").fetchone()["status"], "accepted")
        self.assertEqual(self.client.post("/auth/login", json=dict(username=result["username"],
                                                                  password=self.password)).status_code, 401)
        self.assertEqual(self.client.post("/auth/password", headers=headers, json={
            "current_password": self.password, "new_password": uuid4().hex}).status_code, 403)
        self.assertEqual(self.client.post("/auth/login", json=dict(username="example",
                                                                  password=self.password)).status_code, 200)
        self.assertEqual(self.login(self.token(email="updated@gmail.com")).json()["username"], result["username"])
        self.db.execute("UPDATE users SET is_active=false WHERE id<>%s", (self.admin,))
        self.assertEqual(self.login(self.token()).status_code, 403)
        self.assertEqual(self.client.get("/conversations", headers=headers).status_code, 401)
        events = self.db.execute("SELECT * FROM audit_events WHERE action IN ('account.google_login','invitation.accept')").fetchall()
        self.assertEqual(len(events), 3)
        for secret in (self.email, token, result["token"]):
            self.assertNotIn(secret, str(events))

    def test_invalid_tokens(self):
        self.invite()
        for change in (dict(iss="bad"), dict(aud="other"), dict(azp="other"), dict(exp=1),
                       dict(email_verified=False), dict(nonce="wrong"), dict(sub="")):
            with self.subTest(change=change):
                self.assertEqual(self.login(self.token(**change)).status_code, 401)
        token = self.token()
        self.assertEqual(self.login(token.rsplit(".", 1)[0] + ".AAAA").status_code, 401)
        self.assertEqual(self.db.execute("SELECT count(*) AS n FROM sessions").fetchone()["n"], 0)
        self.assertEqual(self.db.execute("SELECT status FROM invitation_status").fetchone()["status"], "pending")

    def test_invitation_required(self):
        self.assertEqual(self.login(self.token()).status_code, 403)
        self.invite()
        self.db.execute("UPDATE user_invitations SET revoked_at=now(),revoked_by=%s", (self.admin,))
        self.assertEqual(self.login(self.token()).status_code, 403)
        self.invite()
        self.db.execute("""UPDATE user_invitations SET created_at=now()-interval '2 days',
                         expires_at=now()-interval '1 day' WHERE revoked_at IS NULL""")
        self.assertEqual(self.login(self.token()).status_code, 403)
        self.assertEqual(self.db.execute("SELECT count(*) AS n FROM users").fetchone()["n"], 1)

    def test_workspace_and_third_party(self):
        address = "user@example.org"
        self.invite(address)
        self.assertEqual(self.join(self.token(email=address)).status_code, 403)
        self.assertEqual(self.join(self.token(email=address, hd="example.org")).status_code, 200)
        self.assertEqual(self.login(self.token(email=address, hd="example.org", sub="other")).status_code, 403)

    def test_challenge_expiry_and_replay(self):
        self.invite()
        token = self.token()
        self.db.execute("UPDATE google_login_challenges SET expires_at=now()")
        self.assertEqual(self.login(token).status_code, 401)
        token = self.token()
        binding = self.client.cookies.get(google_login.COOKIE)
        self.assertEqual(self.join(token).status_code, 200)
        self.client.cookies.set(google_login.COOKIE, binding)
        self.assertEqual(self.login(token).status_code, 401)

    def test_disabled_and_unavailable(self):
        with patch.object(runtime, "GOOGLE_CLIENT_ID", None):
            self.assertEqual(self.client.post("/auth/google/challenge").status_code, 404)
            self.assertEqual(self.login("unused").status_code, 404)
        self.certs.side_effect = exceptions.TransportError("network")
        self.assertEqual(self.login(self.token()).status_code, 503)
        bad = self.client.post("/auth/google/login", json={"credential": "private", "role": "admin"})
        self.assertEqual(bad.status_code, 422)
        self.assertNotIn("private", bad.text)
