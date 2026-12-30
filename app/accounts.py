"""Local accounts and user-scoped history. Only the server assigns owner IDs."""
import hashlib
import secrets
from uuid import UUID, uuid4

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import APIRouter, Depends, HTTPException, Form, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from langgraph.checkpoint.postgres import PostgresSaver
from pydantic import BaseModel, Field, SecretStr

from app.services import database, answer_cache, audit, freshness
from app.config import settings

router = APIRouter()
hasher = PasswordHasher()
bearer = HTTPBearer(auto_error=False)
dummy = hasher.hash(secrets.token_urlsafe(32))


class LoginCredentials(BaseModel):
    username: str = Field(pattern=r"^[a-zA-Z0-9_.-]{3,48}$")
    password: SecretStr = Field(min_length=1, max_length=256)


class Credentials(LoginCredentials):
    password: SecretStr = Field(min_length=12, max_length=256)


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def current_user(auth: HTTPAuthorizationCredentials | None = Depends(bearer)):
    if auth:
        with database.pool.connection() as db:
            row = db.execute("""SELECT user_id FROM sessions JOIN users ON users.id=sessions.user_id
                                WHERE token_hash=%s AND expires_at>now() AND users.is_active""",
                             (digest(auth.credentials),)).fetchone()
            if row:
                audit.annotate(actor=row["user_id"])
                return row["user_id"]
    raise HTTPException(401, "Sign in to continue.")


def issue(db, user):
    audit.annotate(actor=user["id"])
    token = secrets.token_urlsafe(32)
    db.execute("DELETE FROM sessions WHERE expires_at<=now()")
    db.execute("INSERT INTO sessions(token_hash,user_id,expires_at) VALUES(%s,%s,now()+interval '24 hours')",
               (digest(token), user["id"]))
    return {"token": token, "username": user["username"]}


@router.post("/auth/ticket")
def browser_ticket(auth: HTTPAuthorizationCredentials = Depends(bearer), user=Depends(current_user)):
    ticket = secrets.token_urlsafe(32)
    with database.pool.connection() as db, db.transaction():
        db.execute("DELETE FROM browser_tickets WHERE expires_at<=now() OR session_hash=%s",
                   (digest(auth.credentials),))
        db.execute("INSERT INTO browser_tickets(digest,session_hash) VALUES(%s,%s)",
                   (digest(ticket), digest(auth.credentials)))
    return {"ticket": ticket}


@router.post("/auth/browser")
def browser_login(request: Request, ticket: str = Form(...)):
    # Only the local Streamlit page can redeem this single-use code.
    origin = request.headers.get("origin")
    if origin not in {"http://127.0.0.1:8501", "http://localhost:8501"}:
        raise HTTPException(403)
    token = secrets.token_urlsafe(32)
    with database.pool.connection() as db, db.transaction():
        row = db.execute("""DELETE FROM browser_tickets WHERE digest=%s AND expires_at>now()
                          RETURNING session_hash""", (digest(ticket),)).fetchone()
        if not row:
            raise HTTPException(401)
        changed = db.execute("""UPDATE sessions SET token_hash=%s
                              WHERE token_hash=%s AND expires_at>now() RETURNING user_id""",
                             (digest(token), row["session_hash"]))
        if not changed.rowcount:
            raise HTTPException(401)
        audit.annotate(actor=changed.fetchone()["user_id"])
    response = Response(status_code=204, headers={"Access-Control-Allow-Origin": origin,
                        "Access-Control-Allow-Credentials": "true", "Cache-Control": "no-store"})
    response.set_cookie("rag_session", token, httponly=True, samesite="strict",
                        path="/_stcore/stream", max_age=86400)
    return response


@router.post("/auth/register", status_code=201)
def register(data: Credentials):
    encoded = hasher.hash(data.password.get_secret_value())
    with database.pool.connection() as db, db.transaction():
        user = db.execute("""INSERT INTO users(id,username,password_hash) VALUES(%s,%s,%s)
                           ON CONFLICT DO NOTHING RETURNING id,username""",
                          (uuid4(), data.username.lower(), encoded)).fetchone()
        if not user:
            raise HTTPException(409, "Username is already in use.")
        return issue(db, user)


@router.post("/auth/login")
def login(data: LoginCredentials):
    with database.pool.connection() as db, db.transaction():
        user = db.execute("SELECT id,username,password_hash,is_active FROM users WHERE username=%s FOR SHARE",
                          (data.username.lower(),)).fetchone()
        try:
            hasher.verify(user["password_hash"] if user else dummy, data.password.get_secret_value())
        except VerifyMismatchError:
            raise HTTPException(401, "Invalid username or password.") from None
        if not user or not user["is_active"]:
            raise HTTPException(401, "Invalid username or password.")
        return issue(db, user)


@router.post("/auth/logout")
def logout(auth: HTTPAuthorizationCredentials = Depends(bearer), user=Depends(current_user)):
    with database.pool.connection() as db:
        db.execute("DELETE FROM sessions WHERE token_hash=%s AND user_id=%s", (digest(auth.credentials), user))
    return {"signed_out": True}


@router.post("/auth/logout-others")
def logout_others(auth: HTTPAuthorizationCredentials = Depends(bearer), user=Depends(current_user)):
    with database.pool.connection() as db:
        removed = db.execute("""DELETE FROM sessions WHERE user_id=%s
                              AND token_hash<>%s AND expires_at>now()""",
                             (user, digest(auth.credentials))).rowcount
    return {"removed": removed}


@router.get("/conversations")
def conversations(user=Depends(current_user)):
    with database.pool.connection() as db:
        chats = db.execute("SELECT id,title FROM conversations WHERE user_id=%s ORDER BY updated_at DESC",
                           (user,)).fetchall()
        files = db.execute("SELECT filename,chunks FROM documents WHERE user_id=%s ORDER BY filename",
                           (user,)).fetchall()
        account = db.execute("""SELECT username,auto_memory,role_name,
                             role_name='admin' AS is_admin,
                             ARRAY(SELECT d.name FROM department_members m JOIN departments d ON d.id=m.department_id
                                   WHERE m.user_id=users.id ORDER BY d.name) AS departments,
                             ARRAY(SELECT permission FROM user_permissions
                                   WHERE user_id=users.id ORDER BY permission) AS permissions,
                             (SELECT count(*) FROM sessions WHERE user_id=users.id AND expires_at>now())
                             AS active_session_count FROM users WHERE id=%s""", (user,)).fetchone()
        return {"chats": chats, "files": files, **account}


@router.post("/conversations")
def create(user=Depends(current_user)):
    return database.create_thread(user)


@router.get("/conversations/{thread}")
def messages(thread: UUID, user=Depends(current_user)):
    with database.pool.connection() as db:
        database.owned(db, user, thread)
        rows = db.execute("""SELECT id,role,content,metadata,created_at FROM messages
                           WHERE conversation_id=%s ORDER BY id""", (thread,)).fetchall()
        if settings.TOKEN_INDEX:
            hidden = freshness.transcript(db, user, rows)
            audit.annotate(hidden_answers=hidden)
        return [{**row.pop("metadata"), **row} for row in rows]


@router.delete("/conversations/{thread}")
def delete(thread: UUID, user=Depends(current_user)):
    with database.turn(user, thread) as db:
        PostgresSaver(db).delete_thread(str(thread))
        db.execute("DELETE FROM conversations WHERE id=%s AND user_id=%s", (thread, user))
    answer_cache.invalidate(user, thread)
    return {"deleted": True}
