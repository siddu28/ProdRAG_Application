"""Google Identity Services popup login. Never persist the ID token."""
import secrets
from threading import local
from uuid import uuid4

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from app import runtime
from app.services import audit, database, limits

COOKIE = "synaptra_google_binding"
LINK_COOKIE = "synaptra_google_link"
PATH = "/auth/google"
DENIED = "This Google account is not authorized. Contact your administrator."
INVALID = "Google sign-in could not be verified. Start again."
_http = local()


class Credential(BaseModel):
    model_config = ConfigDict(extra="forbid")
    credential: SecretStr = Field(min_length=1, max_length=16384)


class ConfirmPassword(BaseModel):
    model_config = ConfigDict(extra="forbid")
    current_password: SecretStr = Field(min_length=1, max_length=256)


class LinkCredential(Credential, ConfirmPassword):
    pass


def audience():
    if not runtime.GOOGLE_CLIENT_ID:
        raise HTTPException(404, "Google sign-in is disabled.")
    return runtime.GOOGLE_CLIENT_ID


def binding_key(binding, session_hash, digest):
    # A link must be confirmed in the same authenticated session. Never let
    # an anonymous sign-in challenge authorize an account change.
    return digest(binding if session_hash is None else f"link:{session_hash}:{binding}")


def challenge(response, digest, session_hash=None):
    client_id = audience()
    nonce, binding = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    with limits.admission("google_challenge"), database.pool.connection() as db, db.transaction():
        db.execute("DELETE FROM google_login_challenges WHERE expires_at<=clock_timestamp()")
        db.execute("INSERT INTO google_login_challenges(binding_hash,nonce_hash) VALUES (%s,%s)",
                   (binding_key(binding, session_hash, digest), digest(nonce)))
    cookie = COOKIE if session_hash is None else LINK_COOKIE
    response.set_cookie(cookie, binding, path=PATH, httponly=True, secure=runtime.PRODUCTION,
                        samesite="strict", max_age=300)
    return {"client_id": client_id, "nonce": nonce}


def verify(token, client_id):
    # Lazy import keeps password-only deployments independent of the optional SDK.
    from cachecontrol import CacheControl
    from google.auth import exceptions
    from google.auth.transport.requests import Request
    from google.oauth2.id_token import verify_oauth2_token
    import requests

    if not hasattr(_http, "request"):
        _http.request = Request(session=CacheControl(requests.Session()))

    def fetch(url, **kwargs):
        return _http.request(url, timeout=5, **kwargs)

    try:
        return verify_oauth2_token(token, fetch, audience=client_id)
    except exceptions.TransportError:
        raise HTTPException(503, "Google verification is temporarily unavailable.") from None
    except (exceptions.GoogleAuthError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
        raise HTTPException(401, INVALID) from None


def verified_mailbox(claims):
    email = claims.get("email")
    if not isinstance(email, str) or not email.isascii() or email.count("@") != 1:
        raise HTTPException(403, DENIED)
    email = email.lower()
    # Google may have verified a third-party mailbox only when the account was created.
    if not email.endswith("@gmail.com") and not claims.get("hd"):
        raise HTTPException(403, DENIED)
    return email


def resolve(db, claims):
    # Serialize redemption with invitation changes and account disablement.
    db.execute("SELECT pg_advisory_xact_lock(hashtextextended('account-management',0))")
    subject = claims["sub"]
    user = db.execute("""SELECT u.id,u.username,u.is_active FROM users u
        JOIN user_identities i ON i.user_id=u.id
        WHERE i.provider='google' AND i.provider_user_id=%s FOR UPDATE OF u,i""",
        (subject,)).fetchone()
    if user:
        if not user["is_active"]:
            raise HTTPException(403, DENIED)
        return user

    email = verified_mailbox(claims)
    if db.execute("SELECT 1 FROM user_identities WHERE lower(email)=%s", (email,)).fetchone():
        raise HTTPException(403, DENIED)
    invitation = db.execute("""SELECT id,role_name,department_id FROM user_invitations
        WHERE lower(email)=%s AND accepted_at IS NULL AND revoked_at IS NULL
        AND expires_at>clock_timestamp() FOR UPDATE""", (email,)).fetchone()
    if not invitation:
        raise HTTPException(403, DENIED)

    # The username is a display identifier, never a credential or an account lookup key.
    user_id = uuid4()
    user = db.execute("""INSERT INTO users(id,username,password_hash,role_name)
        VALUES (%s,%s,NULL,%s) RETURNING id,username""",
        (user_id, "google_" + user_id.hex[:16], invitation["role_name"])).fetchone()
    db.execute("INSERT INTO department_members(user_id,department_id) VALUES (%s,%s)",
               (user_id, invitation["department_id"]))
    db.execute("""INSERT INTO user_identities(user_id,provider,provider_user_id,email)
                  VALUES (%s,'google',%s,%s)""", (user_id, subject, email))
    accepted = db.execute("""WITH stamp AS MATERIALIZED (SELECT clock_timestamp() AS ts)
        UPDATE user_invitations SET accepted_at=stamp.ts, accepted_by=%s FROM stamp
        WHERE id=%s AND accepted_at IS NULL AND revoked_at IS NULL AND expires_at>stamp.ts""",
        (user_id, invitation["id"]))
    if accepted.rowcount != 1:
        raise HTTPException(403, DENIED)
    audit.annotate(resource=invitation["id"], invitation_accepted=True)
    return user


def verified_claims(data, request, response, digest, session_hash=None):
    client_id = audience()
    cookie = COOKIE if session_hash is None else LINK_COOKIE
    binding = request.cookies.get(cookie)
    if not binding:
        raise HTTPException(401, INVALID)
    with limits.admission("google_login"):
        # Commit consumption separately so a failed verification cannot reuse a challenge.
        with database.pool.connection() as db, db.transaction():
            pending = db.execute("""DELETE FROM google_login_challenges
                WHERE binding_hash=%s AND expires_at>clock_timestamp() RETURNING nonce_hash""",
                (binding_key(binding, session_hash, digest),)).fetchone()
        if not pending:
            raise HTTPException(401, INVALID)
        claims = verify(data.credential.get_secret_value(), client_id)
        nonce, subject = claims.get("nonce"), claims.get("sub")
        if (not isinstance(nonce, str) or not secrets.compare_digest(digest(nonce), pending["nonce_hash"])
                or claims.get("aud") != client_id or claims.get("azp", client_id) != client_id
                or claims.get("iss") not in ("accounts.google.com", "https://accounts.google.com")
                or not isinstance(subject, str) or not 1 <= len(subject.strip()) <= 255
                or claims.get("email_verified") is not True):
            raise HTTPException(401, INVALID)
    response.delete_cookie(cookie, path=PATH, httponly=True, secure=runtime.PRODUCTION, samesite="strict")
    return claims


def authenticate(data, request, response, digest, issue):
    claims = verified_claims(data, request, response, digest)
    with database.pool.connection() as db, db.transaction():
        return issue(db, resolve(db, claims))


def link(db, user, claims):
    email = verified_mailbox(claims)
    if db.execute("""SELECT 1 FROM user_invitations WHERE lower(email)=%s
                      AND accepted_at IS NULL AND revoked_at IS NULL
                      AND expires_at>clock_timestamp()""", (email,)).fetchone():
        raise HTTPException(409, "Ask an administrator to resolve the pending invitation before linking.")
    # The caller holds the same account-management lock as redemption and invites.
    row = db.execute("""INSERT INTO user_identities(user_id,provider,provider_user_id,email)
        SELECT %s,'google',%s,%s WHERE NOT EXISTS
        (SELECT 1 FROM user_identities WHERE lower(email)=%s)
        ON CONFLICT DO NOTHING RETURNING id""",
        (user, claims["sub"], email, email)).fetchone()
    if not row:
        raise HTTPException(409, "This account or Google identity already has a link.")
    audit.annotate(resource=row["id"])


def unlink(db, user):
    row = db.execute("""DELETE FROM user_identities WHERE user_id=%s
                        AND provider='google' RETURNING id""", (user,)).fetchone()
    if not row:
        raise HTTPException(409, "This account has no Google link.")
    audit.annotate(resource=row["id"])
