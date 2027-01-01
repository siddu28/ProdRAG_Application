"""Local accounts and user-scoped history. Only the server assigns owner IDs."""
import hashlib
import secrets
from uuid import UUID, uuid4

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import APIRouter, Depends, HTTPException, Form, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, SecretStr, field_validator
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from app import runtime, google_login

from app.services import database, audit, freshness, limits
from app.config import settings

class AccountRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def protected(request):
            try:
                response = await handler(request)
            except RequestValidationError:
                if self.path.startswith("/auth/"):
                    # FastAPI validation details otherwise include the submitted input.
                    raise HTTPException(422, "Invalid account details.") from None
                raise
            response.headers["Cache-Control"] = "private, no-store"
            return response

        return protected


router = APIRouter(route_class=AccountRoute)
hasher = PasswordHasher()
bearer = HTTPBearer(auto_error=False)
dummy = hasher.hash(secrets.token_urlsafe(32))


class LoginCredentials(BaseModel):
    username: str = Field(pattern=r"^[a-zA-Z0-9_.-]{3,48}$")
    password: SecretStr = Field(min_length=1, max_length=256)


def acceptable(password):
    return 15 <= len(password.strip()) <= 256 and len(set(password)) > 1


class Credentials(LoginCredentials):
    @field_validator("password")
    @classmethod
    def strong_password(cls, value):
        if not acceptable(value.get_secret_value()):
            raise ValueError("Choose a longer passphrase.")
        return value


class PasswordChange(BaseModel):
    current_password: SecretStr = Field(min_length=1, max_length=256)
    new_password: SecretStr = Field(min_length=1, max_length=256)


def digest(token):
    if runtime.PRODUCTION:
        token = "production:" + token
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
    return {"token": token, "username": user["username"], "production": runtime.PRODUCTION}


@router.post("/auth/ticket")
def browser_ticket(auth: HTTPAuthorizationCredentials = Depends(bearer), user=Depends(current_user)):
    if runtime.PRODUCTION:
        raise HTTPException(403)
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
    if runtime.PRODUCTION or origin not in {"http://127.0.0.1:8501", "http://localhost:8501"}:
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
    if not runtime.REGISTRATION_OPEN:
        raise HTTPException(403, "Self-registration is disabled.")
    with limits.admission("register"):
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
    with limits.admission("login", data.username), database.pool.connection() as db, db.transaction():
        user = db.execute("SELECT id,username,password_hash,is_active FROM users WHERE username=%s FOR SHARE",
                          (data.username.lower(),)).fetchone()
        try:
            hasher.verify(user["password_hash"] if user and user["password_hash"] else dummy,
                          data.password.get_secret_value())
        except VerifyMismatchError:
            raise HTTPException(401, "Invalid username or password.") from None
        if not user or not user["password_hash"] or not user["is_active"]:
            raise HTTPException(401, "Invalid username or password.")
        if runtime.PRODUCTION and not acceptable(data.password.get_secret_value()):
            raise HTTPException(403, "Password update required before deployment.")
        return issue(db, user)


@router.post("/auth/google/challenge")
def google_challenge(response: Response):
    return google_login.challenge(response, digest)


@router.post("/auth/google/login")
def google_sign_in(data: google_login.Credential, request: Request, response: Response):
    return google_login.authenticate(data, request, response, digest, issue)


@router.post("/auth/google/review")
def review_invitation(data: google_login.ReviewInvitation, request: Request, response: Response):
    return google_login.review_invitation(data, request, response, digest)


@router.post("/auth/google/accept")
def accept_invitation(data: google_login.InvitationToken, request: Request, response: Response):
    return google_login.accept_invitation(data, request, response, digest, issue)


@router.get("/auth/identities")
def identities(user=Depends(current_user)):
    with database.pool.connection() as db:
        row = db.execute("""SELECT u.password_hash IS NOT NULL AS has_password,
            i.email AS google_email, i.created_at AS linked_at
            FROM users u LEFT JOIN user_identities i ON i.user_id=u.id AND i.provider='google'
            WHERE u.id=%s AND u.is_active""", (user,)).fetchone()
        if not row:
            raise HTTPException(401)
        return {**row, "google_enabled": bool(runtime.GOOGLE_CLIENT_ID)}


@router.post("/auth/google/link/challenge")
def google_link_challenge(response: Response, auth: HTTPAuthorizationCredentials = Depends(bearer),
                          user=Depends(current_user)):
    return google_login.challenge(response, digest, digest(auth.credentials))


def confirm_password(db, user, session_hash, password):
    row = db.execute("""SELECT id,username,password_hash FROM users
                        WHERE id=%s AND is_active FOR UPDATE""", (user,)).fetchone()
    if not row or not db.execute("""SELECT 1 FROM sessions WHERE user_id=%s AND token_hash=%s
                                    AND expires_at>clock_timestamp() FOR UPDATE""",
                                 (user, session_hash)).fetchone():
        raise HTTPException(401)
    if not row["password_hash"]:
        raise HTTPException(403, "This account has no password.")
    try:
        hasher.verify(row["password_hash"], password)
    except VerifyMismatchError:
        raise HTTPException(403, "Current password is incorrect.") from None
    return row


def update_identity(user, session_hash, password, claims=None):
    with limits.admission("password", user), database.pool.connection() as db, db.transaction():
        db.execute("SELECT pg_advisory_xact_lock(hashtextextended('account-management',0))")
        row = confirm_password(db, user, session_hash, password)
        if runtime.PRODUCTION and not acceptable(password):
            raise HTTPException(403, "Update your password before changing sign-in methods.")
        if claims is None:
            google_login.unlink(db, user)
        else:
            google_login.link(db, user, claims)
        db.execute("DELETE FROM sessions WHERE user_id=%s", (user,))
        return issue(db, row)


@router.post("/auth/google/link")
def link_google(data: google_login.LinkCredential, request: Request, response: Response,
                auth: HTTPAuthorizationCredentials = Depends(bearer), user=Depends(current_user)):
    session_hash = digest(auth.credentials)
    claims = google_login.verified_claims(data, request, response, digest, session_hash)
    return update_identity(user, session_hash, data.current_password.get_secret_value(), claims)


@router.post("/auth/google/unlink")
def unlink_google(data: google_login.ConfirmPassword,
                  auth: HTTPAuthorizationCredentials = Depends(bearer), user=Depends(current_user)):
    # Keep removal available even if new Google logins are switched off.
    return update_identity(user, digest(auth.credentials), data.current_password.get_secret_value())


@router.post("/auth/password")
def change_password(data: PasswordChange, auth: HTTPAuthorizationCredentials = Depends(bearer),
                    user=Depends(current_user)):
    current = data.current_password.get_secret_value()
    new = data.new_password.get_secret_value()
    with limits.admission("password", user), database.pool.connection() as db, db.transaction():
        row = confirm_password(db, user, digest(auth.credentials), current)
        if new == current or not acceptable(new):
            raise HTTPException(422, "Choose a different passphrase with at least 15 characters.")
        db.execute("UPDATE users SET password_hash=%s WHERE id=%s", (hasher.hash(new), user))
        db.execute("DELETE FROM sessions WHERE user_id=%s", (user,))
        return issue(db, row)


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
        account = db.execute("""SELECT username,auto_memory,role_name,password_hash IS NULL AS passwordless,
                             role_name='admin' AS is_admin,
                             ARRAY(SELECT d.name FROM department_members m JOIN departments d ON d.id=m.department_id
                                   WHERE m.user_id=users.id ORDER BY d.name) AS departments,
                             ARRAY(SELECT permission FROM user_permissions
                                   WHERE user_id=users.id ORDER BY permission) AS permissions,
                             (SELECT count(*) FROM sessions WHERE user_id=users.id AND expires_at>now())
                             AS active_session_count FROM users WHERE id=%s""", (user,)).fetchone()
        if account.pop("passwordless"):
            identity = db.execute("""SELECT display_name,email FROM user_identities
                                     WHERE user_id=%s AND provider='google'""", (user,)).fetchone()
            account["display_name"] = google_login.display_name(identity) if identity else "Member"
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
    from langgraph.checkpoint.postgres import PostgresSaver
    from app.services import answer_cache
    with database.turn(user, thread) as db:
        PostgresSaver(db).delete_thread(str(thread))
        db.execute("DELETE FROM conversations WHERE id=%s AND user_id=%s", (thread, user))
    answer_cache.invalidate(user, thread)
    return {"deleted": True}
