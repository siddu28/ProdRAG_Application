"""Run from repository root with the local API environment and a built frontend."""
import os
import json
import asyncio
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock
from uuid import UUID, uuid4
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from threading import RLock, Thread
from types import SimpleNamespace
from urllib.request import urlopen

import psycopg
import uvicorn
from fastapi import FastAPI, Depends, UploadFile, HTTPException, Form
from fastapi.responses import StreamingResponse

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.environ["LOCAL_RAG"] = "true"
os.environ["RAG_ALLOW_REGISTRATION"] = "true"
from app.accounts import database, router, current_user, hasher
from app import administration, invitations, google_login, runtime
from app.services import audit
from app.services import limits, health

limits.PREFIX = "rag:tests:" + uuid4().hex + ":"
limits.POLICIES["chat"] = (3, 60, 1, 2)

app = FastAPI()
app.include_router(administration.router)
app.include_router(invitations.routes(current_user))
app.include_router(audit.routes(current_user))
for route in router.routes:
    if route.path.startswith("/auth/google/") or route.path in {"/auth/identities", "/auth/login", "/auth/register", "/auth/password", "/auth/logout", "/auth/logout-others", "/conversations"}:
        app.router.routes.append(route)


@app.get("/conversations/{thread}")
def read_chat(thread: UUID, user=Depends(current_user)):
    database.owned(db, user, thread)
    rows = db.execute("SELECT id,role,content,metadata FROM messages WHERE conversation_id=%s ORDER BY id", (thread,))
    return [{**row.pop("metadata"), **row} for row in rows]


def chat_slot(user=Depends(current_user)):
    with limits.admission("chat", user):
        yield user


@app.post("/query/stream")
def sample_answer(payload: dict, user=Depends(chat_slot)):
    thread = UUID(payload["thread_id"])
    database.owned(db, user, thread)
    async def lines():
        yield '{"progress":"Searching documents"}\n'
        if payload["q"] == "Model cooldown fixture":
            yield json.dumps({"result": {"status": "error", "retry_after": 7,
                                         "answer": "Groq rate limit reached. Try again in 7 seconds."}}) + "\n"
            return
        await asyncio.sleep(.7)
        result = dict(question=payload["q"], answer="**Annual leave** is 25 days.", status="Knowledge base",
                      sources=["CONTENT: Policy.txt\nEmployees receive 25 days."], steps=["Searching documents"],
                      seconds=0.7, tokens=91, calls=1, thought_process=["private"])
        database.record(db, thread, payload["q"], result)
        yield json.dumps({"result": result}) + "\n"
    return StreamingResponse(lines(), media_type="application/x-ndjson")


health.probes = lambda: {"PostgreSQL": lambda: True, "Groq cooldown": lambda: True}
app.include_router(health.routes(current_user))


@app.post("/memories/episodes/{message_id}")
def save_episode(message_id: int, user=Depends(current_user)):
    row = db.execute("SELECT role FROM messages JOIN conversations ON conversation_id=conversations.id WHERE messages.id=%s AND user_id=%s", (message_id,user)).fetchone()
    assert row and row["role"] == "assistant"
    return {"id": uuid4()}


@app.get("/memories")
def list_memories(user=Depends(current_user)):
    return db.execute("SELECT * FROM test_memories WHERE user_id=%s",(user,)).fetchall()


@app.post("/memories")
def add_memory(data: dict, user=Depends(current_user)):
    return db.execute("INSERT INTO test_memories(id,user_id,kind,body) VALUES(%s,%s,%s,%s) RETURNING id",
                      (uuid4(),user,data["kind"],data["body"])).fetchone()


@app.put("/memories/automatic")
def automatic(data: dict, user=Depends(current_user)):
    db.execute("UPDATE users SET auto_memory=%s WHERE id=%s",(data["enabled"],user))
    return data


@app.put("/memories/{item}")
def update_memory(item: UUID, data: dict, user=Depends(current_user)):
    return db.execute("UPDATE test_memories SET body=%s WHERE id=%s AND user_id=%s AND kind=%s RETURNING id",
                      (data["body"],item,user,data["kind"])).fetchone()


@app.delete("/memories/{item}")
def delete_memory(item: UUID, user=Depends(current_user)):
    db.execute("DELETE FROM test_memories WHERE id=%s AND user_id=%s",(item,user))
    return {"deleted": True}


# Exercise the real multipart proxy and review controls without indexing test files.
doc_id, base, revision = (str(uuid4()) for _ in range(3))
versions = [dict(filename="Guide.txt", source="Guide.txt", document_id=doc_id,
                 version_id=base, current_id=base, version_number=1, status="active",
                 visibility="private", shared=False, staged=False, source_authority="reference",
                 chunks=1, recipients=[], departments=[])]


@app.get("/documents/versions")
def inventory(user=Depends(current_user)):
    return versions


@app.get("/documents/departments")
def departments(user=Depends(current_user)):
    return [{"id": doc_id, "name": "DevOps"}]


@app.post("/documents")
async def upload(file: UploadFile, choice: str | None = None, user=Depends(current_user),
                 visibility: str = Form("private"), departments: list[str] = Form([])):
    text = (await file.read()).decode()
    if file.filename == "DevOps.txt":
        assert visibility == "departments" and departments == [doc_id]
        if choice == "separate":
            return dict(action="new", version=1, name=file.filename, chunks=1)
        raise HTTPException(409, {"matches":[dict(name="Finance.txt", previous_version=1, target=base,
            classification="complementary", similarity=.655, coverage=.33, reason="similar content", changes=[])]})
    if text == "25 days":
        return dict(action="duplicate", match="binary", version=1, name="Guide.txt", chunks=1)
    if text != "30 days" or file.filename != "Update.txt":
        raise HTTPException(422, "Unexpected test file")
    if not choice:
        raise HTTPException(409, {"matches": [dict(name="Guide.txt", previous_version=1, target=base,
            classification="potential_conflict", similarity=.97, coverage=1, reason="similar content",
            changes=[dict(previous="25 days", incoming="30 days", signals=["number"])])]})
    if choice != base:
        raise HTTPException(409, "Wrong target")
    versions.insert(0, dict(versions[0], version_id=revision, version_number=2, source=file.filename,
                            status="pending", staged=True))
    return dict(action="revision", version=2, name="Guide.txt", chunks=1)


@app.post("/documents/versions/compare")
def compare(payload: dict, user=Depends(current_user)):
    assert payload == dict(previous=base, incoming=revision)
    return dict(previous=1, incoming=2, reviewed=0, uncertain=0, cached=True, counts={"modified": 1},
                items=[dict(kind="modified", reason="number", previous="25 days", incoming="30 days")])


@app.post("/documents/versions/{version}/publish")
def publish(version: str, current: str, user=Depends(current_user)):
    assert version == revision and current == base
    for row in versions:
        row.update(current_id=revision, staged=False, status="active" if row["version_id"] == revision else "superseded")
    return {"status": "active"}


with psycopg.connect(**database.pool.kwargs) as db, db.transaction(force_rollback=True):
    # Empty session-local copies prevent test requests reading or writing live accounts.
    for name in ("users", "sessions", "department_members", "departments",
                 "documents", "conversations", "user_invitations","user_identities","google_login_challenges","invitation_delivery"):
        db.execute(f"CREATE TEMP TABLE {name} (LIKE public.{name} INCLUDING DEFAULTS)")
    db.execute("""CREATE TEMP VIEW invitation_status AS SELECT i.*,
        CASE WHEN accepted_at IS NOT NULL THEN 'accepted' WHEN revoked_at IS NOT NULL THEN 'revoked'
        WHEN expires_at<=clock_timestamp() THEN 'expired' ELSE 'pending' END AS status FROM user_invitations i""")
    db.execute("INSERT INTO departments(name) VALUES ('Test Finance')")
    # This isolated process uses a simulated browser credential. Backend tests
    # separately exercise Google's actual verifier with locally signed tokens.
    runtime.GOOGLE_CLIENT_ID = "1234-local.apps.googleusercontent.com"
    def fixture_claims(token, client_id):
        subject, nonce = token.split(":")
        return dict(iss="https://accounts.google.com", aud=client_id, sub=subject,
                    email=subject+"@gmail.com", email_verified=True, name="Priya Rao", nonce=nonce)
    google_login.verify = fixture_claims
    db.execute("CREATE TEMP TABLE messages (LIKE public.messages INCLUDING DEFAULTS INCLUDING IDENTITY)")
    db.execute("CREATE TEMP TABLE test_memories (id uuid,user_id uuid,kind text,body text,automatic boolean DEFAULT false,updated_at timestamptz DEFAULT now())")
    db.execute("CREATE TEMP TABLE audit_events (LIKE public.audit_events INCLUDING DEFAULTS INCLUDING IDENTITY)")
    db.execute("CREATE TEMP TABLE roles AS SELECT name FROM public.roles")
    db.execute("CREATE TEMP TABLE role_permissions AS SELECT * FROM public.role_permissions")
    db.execute("""CREATE TEMP VIEW user_permissions AS SELECT u.id user_id,r.permission FROM users u
                JOIN role_permissions r USING(role_name) WHERE u.is_active
                UNION SELECT id,'departments.share' FROM users WHERE username LIKE 'library_%'""")
    password = uuid4().hex
    for username, role in [("atlas_admin","admin"),("sky","editor"),("river","manager"),("ember","viewer")]:
        uid = uuid4()
        db.execute("INSERT INTO users(id,username,password_hash,role_name) VALUES(%s,%s,%s,%s)",
                   (uid,username,hasher.hash(password),role))
        if username == "sky":
            db.execute("""INSERT INTO sessions(token_hash,user_id,expires_at)
                       SELECT md5(random()::text),%s,now()+n*interval '1 hour' FROM generate_series(1,2) n""",(uid,))
    db.execute("""INSERT INTO audit_events(actor_id,action,outcome,http_status)
                SELECT users.id,'document.share','denied',403 FROM users,generate_series(1,31)
                WHERE username='sky'""")
    db.execute("INSERT INTO audit_events(action,outcome,http_status) VALUES ('account.login','allowed',200)")
    # All TEMP tables belong to one connection. Concurrent browser requests
    # must not interleave independent transaction scopes on that connection.
    lease = RLock()
    @contextmanager
    def test_connection():
        with lease:
            yield db
    database.pool = SimpleNamespace(connection=test_connection)
    # Capture MIME content only inside the isolated test runner.
    mailbox = TemporaryDirectory()
    message_file = Path(mailbox.name) / "invitation.html"
    mail = invitations.invitation_mail
    mail.settings = lambda: ("http://127.0.0.1:3001", "test@example.org", "fixture")
    mail.SMTP_SSL = MagicMock()
    mail.SMTP_SSL.return_value.__enter__.return_value.send_message.side_effect = (
        lambda msg: message_file.write_text(msg.get_body(("html",)).get_content(), encoding="utf8")
    )
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=8108, log_level="error"))
    thread = Thread(target=server.run, daemon=True)
    thread.start()
    env = dict(os.environ, TEST_INVITE_PATH=str(message_file), TEST_ADMIN_PASSWORD=password, ATLAS_BACKEND_URL="http://127.0.0.1:8108",
               TEST_URL="http://127.0.0.1:3001", ISOLATED_AUTH="1", NEXT_TELEMETRY_DISABLED="1")
    os.chdir(ROOT / "frontend")
    node = subprocess.Popen(["node", "node_modules/next/dist/bin/next", "start", "-H",
                             "127.0.0.1", "-p", "3001"], env=env)
    try:
        for _ in range(60):
            if not thread.is_alive() or node.poll() is not None:
                raise RuntimeError("Isolated test servers failed to start")
            try:
                with urlopen(env["TEST_URL"] + "/api/atlas/health", timeout=1):
                    break
            except OSError:
                time.sleep(.25)
        else:
            raise RuntimeError("Test servers timed out")
        subprocess.run(["node", "node_modules/@playwright/test/cli.js", "test", *sys.argv[1:]], env=env, check=True)
    finally:
        node.terminate()
        node.wait(timeout=10)
        server.should_exit = True
        thread.join(timeout=5)
        mailbox.cleanup()
