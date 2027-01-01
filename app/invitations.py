"""Administrator-managed Google invitations. Creating one grants no session."""
import re
import secrets
from smtplib import SMTPAuthenticationError
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.accounts import digest
from app.services import audit, database, invitation_mail


class Lifetime(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    expires_in_hours: int = Field(default=48, strict=True, ge=1, le=720)


class Invitation(Lifetime):
    email: str = Field(max_length=254)
    role_name: str = Field(min_length=1, max_length=64)
    department_id: UUID

    @field_validator("email")
    @classmethod
    def mailbox(cls, value):
        # Accept a single ASCII mailbox. Google ownership is verified at redemption.
        local, _, domain = value.rpartition("@")
        if (not re.fullmatch(r"[a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}", local)
                or local.startswith(".") or local.endswith(".") or ".." in local
                or "." not in domain or any(not re.fullmatch(
                    r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?", label)
                    for label in domain.split("."))):
            raise ValueError("Enter one email address.")
        return value.lower()


def authorize_write(db, actor):
    # Share the lock with account edits and check grants after waiting for it.
    db.execute("SELECT pg_advisory_xact_lock(hashtextextended('account-management',0))")
    database.require_permission(db, actor, "users.manage")


def issue(db, actor, data):
    if not db.execute("SELECT 1 FROM roles WHERE name=%s", (data.role_name,)).fetchone():
        raise HTTPException(422, "Unknown role.")
    department = db.execute("SELECT name FROM departments WHERE id=%s", (data.department_id,)).fetchone()
    if not department:
        raise HTTPException(422, "Unknown department.")
    if db.execute("SELECT 1 FROM user_identities WHERE lower(email)=%s", (data.email,)).fetchone():
        raise HTTPException(409, "This address is linked to an existing account.")
    try:
        config = invitation_mail.settings()
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None
    db.execute("""UPDATE user_invitations SET revoked_by=%s, revoked_at=clock_timestamp()
                  WHERE lower(email)=%s AND accepted_at IS NULL AND revoked_at IS NULL
                  AND expires_at<=clock_timestamp()""", (actor, data.email))
    row = db.execute("""INSERT INTO user_invitations
        (email,role_name,department_id,invited_by,created_at,expires_at)
        VALUES (%s,%s,%s,%s,clock_timestamp(),clock_timestamp()+make_interval(hours=>%s))
        ON CONFLICT DO NOTHING RETURNING id,created_at,expires_at""",
        (data.email, data.role_name, data.department_id, actor, data.expires_in_hours)).fetchone()
    if not row:
        raise HTTPException(409, "An invitation is already pending for this address.")
    audit.annotate(resource=row["id"], role_name=data.role_name,
                   department_id=str(data.department_id), hours=data.expires_in_hours)
    token = secrets.token_urlsafe(32)
    db.execute("INSERT INTO invitation_delivery(invitation_id,token_hash) VALUES (%s,%s)",
               (row["id"], digest(token)))
    return row, data, department["name"], token, config


def deliver(row, data, department, token, config):
    error = None
    # Release the account management lock before waiting for SMTP.
    try:
        outcome = invitation_mail.send(data.email, data.role_name, department, row["expires_at"], token, config)
    except (OSError, ValueError, KeyError) as exc:
        error = ("Gmail rejected the sender credentials. Check the app password and reissue."
                 if isinstance(exc, SMTPAuthenticationError) else
                 "Gmail delivery failed. Check the address and SMTP connection, then reissue.")
        outcome = "failed"
        audit.annotate(failed=True)
    with database.pool.connection() as db:
        db.execute("""UPDATE invitation_delivery SET delivery=%s,
                   token_hash=CASE WHEN %s='failed' THEN NULL ELSE token_hash END
                   WHERE invitation_id=%s""", (outcome, outcome, row["id"]))
    audit.annotate(delivery=outcome)
    return {**row, "delivery": outcome, "delivery_error": error}


def routes(current_user):
    router = APIRouter(prefix="/admin/invitations", tags=["Administration"])

    @router.get("")
    def listing(response: Response, user=Depends(current_user),
                status: Literal["pending", "expired", "revoked", "accepted"] | None = None,
                limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0)):
        response.headers["Cache-Control"] = "private, no-store"
        with database.pool.connection() as db:
            database.require_permission(db, user, "users.manage")
            rows = db.execute("""SELECT i.*, d.name AS department, u.username AS inviter, m.delivery
                FROM invitation_status i JOIN departments d ON d.id=i.department_id
                JOIN users u ON u.id=i.invited_by
                LEFT JOIN invitation_delivery m ON m.invitation_id=i.id
                WHERE (%s::text IS NULL OR i.status=%s)
                ORDER BY i.created_at DESC, i.id DESC LIMIT %s OFFSET %s""",
                (status, status, limit + 1, offset)).fetchall()
            try:
                origin, _, _ = invitation_mail.settings()
                notice = ("Gmail links open only on this computer while using localhost."
                          if origin.startswith("http://") else None)
            except ValueError as exc:
                notice = str(exc)
            return {"mail_notice": notice, "invitations": rows[:limit], "has_more": len(rows) > limit}

    @router.post("", status_code=201)
    def create(data: Invitation, user=Depends(current_user)):
        with database.pool.connection() as db, db.transaction():
            authorize_write(db, user)
            message = issue(db, user, data)
        return deliver(*message)

    @router.post("/{target}/revoke")
    def revoke(target: UUID, user=Depends(current_user)):
        with database.pool.connection() as db, db.transaction():
            authorize_write(db, user)
            row = db.execute("""UPDATE user_invitations SET revoked_at=clock_timestamp(),revoked_by=%s
                WHERE id=%s AND accepted_at IS NULL AND revoked_at IS NULL
                AND expires_at>clock_timestamp() RETURNING id,revoked_at""", (user, target)).fetchone()
            if not row:
                raise HTTPException(409, "Only a pending invitation can be revoked.")
            return row

    @router.post("/{target}/reissue", status_code=201)
    def reissue(target: UUID, data: Lifetime, user=Depends(current_user)):
        with database.pool.connection() as db, db.transaction():
            authorize_write(db, user)
            old = db.execute("SELECT * FROM user_invitations WHERE id=%s FOR UPDATE", (target,)).fetchone()
            if not old:
                raise HTTPException(404, "Invitation not found.")
            if old["accepted_at"] or db.execute("""SELECT 1 FROM user_invitations
                    WHERE lower(email)=lower(%s) AND created_at>%s""",
                    (old["email"], old["created_at"])).fetchone():
                raise HTTPException(409, "Only the latest unaccepted invitation can be reissued.")
            db.execute("""UPDATE user_invitations SET revoked_at=clock_timestamp(),revoked_by=%s
                          WHERE id=%s AND revoked_at IS NULL""", (user, target))
            audit.annotate(previous_invitation=str(target))
            message = issue(db, user, Invitation(email=old["email"], role_name=old["role_name"],
                         department_id=old["department_id"], expires_in_hours=data.expires_in_hours))
        return deliver(*message)

    return router
