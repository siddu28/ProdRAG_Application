"""Persist a comparison only for a pair the caller can inspect together."""
from uuid import UUID

from fastapi import HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel

from app.config import settings
from app.guardrails import frameworks
from app.ingestion import processor, publication, reviews, version_diff
from app.services import database

ALGORITHM = "passage-v1"


class ComparisonRequest(BaseModel):
    previous: UUID
    incoming: UUID
    review: UUID | None = None


def authorize(db, user, request):
    database.require_permission(db, user, "documents.read")
    denied = HTTPException(404, "This version pair is unavailable. Refresh the document list.")
    rows = db.execute("""SELECT c.owner_id,v.* FROM document_versions v JOIN document_catalog c USING(document_id)
        WHERE v.version_id IN (%s,%s) AND v.profile=%s AND v.status <> 'failed'
        ORDER BY v.version_number""", (request.previous, request.incoming, settings.PROFILE)).fetchall()
    if (len(rows) != 2 or rows[0]["document_id"] != rows[1]["document_id"]
            or rows[0]["version_id"] != request.previous):
        raise denied
    if request.review is None:
        if rows[0]["owner_id"] != user:
            raise denied
    else:
        database.require_permission(db, user, "documents.review")
        assignment = db.execute("SELECT 1" + reviews._INBOX +
            " AND r.id=%s AND r.base_version=%s AND r.version_id=%s",
            (settings.PROFILE, user, request.review, request.previous, request.incoming)).fetchone()
        if not assignment or str(request.previous) not in publication.visible_versions(db, user):
            raise denied
    return rows


def guarded_text(row):
    raw = publication.artifacts(row)[0]
    text = processor.extract_text(str(raw), raw.name)
    if not text:
        raise ValueError("Missing text")
    return frameworks.upload_text(text)


def report(db, user, request):
    rows = authorize(db, user, request)
    key = (request.previous, request.incoming, ALGORITHM)
    db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
               (f"compare:{request.previous}:{request.incoming}",))
    saved = db.execute("""SELECT report FROM document_comparisons
                         WHERE previous_id=%s AND incoming_id=%s AND algorithm=%s""", key).fetchone()
    if saved:
        result = saved["report"]
    else:
        try:
            result = version_diff.compare_text(*(guarded_text(row) for row in rows))
        except (ValueError, KeyError, OSError) as exc:
            raise HTTPException(409, "Unable to compare these documents. Check the files and their size.") from exc
        db.execute("""INSERT INTO document_comparisons(document_id,previous_id,incoming_id,algorithm,report)
                      VALUES (%s,%s,%s,%s,%s)""", (rows[0]["document_id"], *key, Jsonb(result)))
    # Recheck after waiting for another writer or the model, including timed sharing.
    authorize(db, user, request)
    return dict(**result, cached=bool(saved), previous=rows[0]["version_number"], incoming=rows[1]["version_number"])
