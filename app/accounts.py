"""Local accounts and user-scoped history. Only the server assigns owner IDs."""
import hashlib
import secrets
from uuid import UUID, uuid4

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from langgraph.checkpoint.postgres import PostgresSaver
from pydantic import BaseModel, Field, SecretStr

from app.services import database, answer_cache

router = APIRouter()
hasher = PasswordHasher()
bearer = HTTPBearer(auto_error=False)
dummy = hasher.hash(secrets.token_urlsafe(32))


class Credentials(BaseModel):
    username: str = Field(pattern=r"^[a-zA-Z0-9_.-]{3,48}$")
    password: SecretStr = Field(min_length=12, max_length=256)


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def current_user(auth: HTTPAuthorizationCredentials | None = Depends(bearer)):
    if auth:
        with database.pool.connection() as db:
            row = db.execute("""SELECT user_id FROM sessions WHERE token_hash=%s AND expires_at>now()""",
                             (digest(auth.credentials),)).fetchone()
            if row:
                return row["user_id"]
    raise HTTPException(401, "Sign in to continue.")


def issue(db, user):
    token = secrets.token_urlsafe(32)
    db.execute("DELETE FROM sessions WHERE expires_at<=now()")
    db.execute("INSERT INTO sessions VALUES(%s,%s,now()+interval '24 hours')",
               (digest(token), user["id"]))
    return {"token": token, "username": user["username"]}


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
def login(data: Credentials):
    with database.pool.connection() as db:
        user = db.execute("SELECT id,username,password_hash FROM users WHERE username=%s",
                          (data.username.lower(),)).fetchone()
        try:
            hasher.verify(user["password_hash"] if user else dummy, data.password.get_secret_value())
        except VerifyMismatchError:
            raise HTTPException(401, "Invalid username or password.") from None
        if not user:
            raise HTTPException(401, "Invalid username or password.")
        return issue(db, user)


@router.post("/auth/logout")
def logout(auth: HTTPAuthorizationCredentials = Depends(bearer), user=Depends(current_user)):
    with database.pool.connection() as db:
        db.execute("DELETE FROM sessions WHERE token_hash=%s AND user_id=%s", (digest(auth.credentials), user))
    return {"signed_out": True}


@router.get("/conversations")
def conversations(user=Depends(current_user)):
    with database.pool.connection() as db:
        chats = db.execute("SELECT id,title FROM conversations WHERE user_id=%s ORDER BY updated_at DESC",
                           (user,)).fetchall()
        files = db.execute("SELECT filename,chunks FROM documents WHERE user_id=%s ORDER BY filename",
                           (user,)).fetchall()
        return {"chats": chats, "files": files}


@router.post("/conversations")
def create(user=Depends(current_user)):
    return database.create_thread(user)


@router.get("/conversations/{thread}")
def messages(thread: UUID, user=Depends(current_user)):
    with database.pool.connection() as db:
        database.owned(db, user, thread)
        rows = db.execute("""SELECT role,content,metadata,created_at FROM messages
                           WHERE conversation_id=%s ORDER BY id""", (thread,)).fetchall()
        return [{**row.pop("metadata"), **row} for row in rows]


@router.delete("/conversations/{thread}")
def delete(thread: UUID, user=Depends(current_user)):
    with database.turn(user, thread) as db:
        PostgresSaver(db).delete_thread(str(thread))
        db.execute("DELETE FROM conversations WHERE id=%s AND user_id=%s", (thread, user))
    answer_cache.invalidate(user, thread)
    return {"deleted": True}
