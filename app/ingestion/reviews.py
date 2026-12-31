"""Explicit review of staged revisions. No implicit access to an author's library."""
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.accounts import current_user
from app.config import settings
from app.guardrails import frameworks
from app.ingestion.publication import artifacts, publish, visible_versions
from app.services import answer_cache, database, audit

router = APIRouter(prefix="/reviews")


class Submission(BaseModel):
    reviewer_id: UUID
    current: UUID


class Decision(BaseModel):
    action: Literal["approve", "reject", "withdraw"]
    note: str = Field(default="", max_length=500)


@router.get("/reviewers")
def reviewers(user=Depends(current_user)):
    with database.pool.connection() as db:
        database.require_permission(db, user, "documents.revise")
        return db.execute("""SELECT id,username,role_name FROM users
                             WHERE id IN (SELECT eligible_reviewers(%s)) ORDER BY username""", (user,)).fetchall()


def submit(db, owner, version, data):
    db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", ("upload:" + str(owner),))
    if not db.execute("SELECT 1 WHERE %s IN (SELECT eligible_reviewers(%s))",
                      (data.reviewer_id, owner)).fetchone():
        raise HTTPException(403, "Choose another eligible reviewer.")
    row = db.execute("""SELECT v.version_id FROM document_versions v JOIN document_catalog c USING(document_id)
        JOIN document_versions a ON a.document_id=c.document_id AND a.status='active'
        WHERE c.owner_id=%s AND v.version_id=%s AND v.staged AND v.status='pending'
          AND v.profile=%s AND a.version_id=%s AND NOT EXISTS (
              SELECT FROM document_reviews r WHERE r.version_id=v.version_id AND r.state<>'withdrawn')
        FOR UPDATE OF v""", (owner, version, settings.PROFILE, data.current)).fetchone()
    if not row:
        raise HTTPException(409, "Refresh and choose an available staged revision.")
    return db.execute("""INSERT INTO document_reviews(version_id,base_version,reviewer_id)
                       VALUES (%s,%s,%s) RETURNING id""", (version, data.current, data.reviewer_id)).fetchone()


@router.post("/submit/{version}")
def request_review(version: UUID, data: Submission, user=Depends(current_user)):
    with database.pool.connection() as db, db.transaction():
        result = submit(db, user, version, data)
        audit.annotate(reviewer=str(data.reviewer_id), review_id=str(result["id"]))
        return result


# Only assigned reviewers can inspect pending content, and only while still eligible.
_INBOX = """ FROM document_reviews r JOIN document_versions v USING(version_id)
    JOIN document_catalog c USING(document_id)
    JOIN users author ON author.id=c.owner_id
    WHERE r.state='pending' AND v.staged AND v.status='pending' AND v.profile=%s
      AND r.reviewer_id=%s AND r.reviewer_id IN (SELECT eligible_reviewers(c.owner_id))"""


@router.get("")
def inbox(user=Depends(current_user)):
    with database.pool.connection() as db:
        database.require_permission(db, user, "documents.review")
        rows = db.execute("""SELECT r.id,r.base_version,r.version_id,c.filename,author.username,v.version_number,v.chunks,
            v.effective_from,v.effective_until,v.source_authority,r.submitted_at,c.visibility"""
            + _INBOX + " ORDER BY r.submitted_at", (settings.PROFILE, user)).fetchall()
        visible = set(visible_versions(db, user)) if rows else set()
        for row in rows:
            base = row.pop("base_version")
            if str(base) in visible:
                row["base_version"] = base
        return rows


@router.get("/{review}/preview")
def preview(review: UUID, user=Depends(current_user)):
    with database.pool.connection() as db:
        row = db.execute("SELECT c.owner_id,v.*" + _INBOX + " AND r.id=%s",
                         (settings.PROFILE, user, review)).fetchone()
    if not row:
        raise HTTPException(404, "Review unavailable.")
    try:
        chunks = artifacts(row)[3]
    except (ValueError, OSError, KeyError) as exc:
        raise HTTPException(409, "Could not verify the staged revision.") from exc
    return {"chunks": chunks}


def decide(db, actor, review, data):
    # Lock in publication order, then recheck status to prevent double decisions.
    owner = db.execute("""SELECT c.owner_id FROM document_reviews r JOIN document_versions v USING(version_id)
        JOIN document_catalog c USING(document_id) WHERE r.id=%s AND (c.owner_id=%s OR r.reviewer_id=%s)""",
        (review, actor, actor)).fetchone()
    if not owner:
        raise HTTPException(404, "Review unavailable.")
    owner = owner["owner_id"]
    db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", ("upload:" + str(owner),))
    row = db.execute("SELECT * FROM document_reviews WHERE id=%s AND state='pending' FOR UPDATE",
                     (review,)).fetchone()
    if not row:
        raise HTTPException(409, "This review has already been closed.")
    if data.action == "withdraw":
        if actor != owner:
            raise HTTPException(403, "Only the submitter may withdraw.")
        state = "withdrawn"
    else:
        if not db.execute("SELECT 1" + _INBOX + " AND r.id=%s", (settings.PROFILE, actor, review)).fetchone():
            raise HTTPException(403, "You are not an eligible reviewer for this revision.")
        state = "approved" if data.action == "approve" else "rejected"
    note = data.note.strip()
    if state == "rejected" and not note:
        raise HTTPException(422, "Give the author a reason for rejection.")
    if note and frameworks.issue(note):
        raise HTTPException(422, "Remove sensitive details or unsafe instructions from the note.")
    db.execute("UPDATE document_reviews SET state=%s,note=%s,decided_at=clock_timestamp() WHERE id=%s",
               (state, note, review))
    if state == "approved":
        # Both the decision and the active version switch commit only after index verification.
        publish(db, owner, row["version_id"], row["base_version"])
    return owner, state


@router.post("/{review}/decision")
def decision(review: UUID, data: Decision, user=Depends(current_user)):
    try:
        with database.pool.connection() as db, db.transaction():
            owner, state = decide(db, user, review, data)
    except (HTTPException, frameworks.Unavailable):
        raise
    except Exception as exc:
        raise HTTPException(503, "Review could not be completed. Refresh and check the search index.") from exc
    audit.annotate(decision=state, owner=str(owner))
    if state == "approved":
        answer_cache.invalidate(owner)
    return {"state": state}
