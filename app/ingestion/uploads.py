import hashlib
from datetime import UTC, date, datetime, time
from pydantic import BaseModel
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from uuid import UUID
from typing import Annotated, Literal
from app.accounts import current_user
from app.config import settings
from app.guardrails.frameworks import issue, Unavailable
from app.services import database
from zipfile import ZipFile

from fastapi import APIRouter, Depends, HTTPException, UploadFile, Form
import logfire

from app.ingestion.processor import process_file
from app.ingestion.versioning import classify_upload
from app.services import answer_cache

router = APIRouter()
MAX_BYTES = 10 * 1024 * 1024
EXTENSIONS = {".txt", ".md", ".csv", ".pdf", ".docx", ".pptx", ".html", ".htm"}


def workspace_key(value):
    return hashlib.sha256(str(value).encode()).hexdigest()[:24] if value else ""


@router.get("/documents/versions")
def versions(user=Depends(current_user)):
    if not settings.TOKEN_INDEX:
        return []
    with database.pool.connection() as db:
        return document_inventory(db, user, settings.PROFILE)


def document_inventory(db, user, profile):
    from app.services.retrieval.temporal import select, timeline
    now = datetime.now(UTC)
    periods = timeline(db, user, profile)
    current = {p.version for p in select(periods, "current", now)}
    upcoming = {p.version for p in periods if p.start > now}
    rows = db.execute("""SELECT c.document_id,c.filename,c.owner_id IS DISTINCT FROM %s AS shared,
                    CASE WHEN c.owner_id IS NULL THEN 'everyone' ELSE c.visibility END AS visibility,
                    ARRAY(SELECT r.user_id FROM document_recipients r
                          WHERE r.document_id=c.document_id AND c.owner_id=%s) AS recipients,
                    v.version_id,v.version_number,v.chunks,v.status,
                    v.effective_from,v.effective_until,v.source_authority,
                    v.raw_key,active.version_id AS current_id
            FROM accessible_documents(%s) c JOIN document_versions v USING(document_id)
            JOIN document_versions active ON active.document_id=c.document_id AND active.status='active'
            WHERE active.profile=%s AND NOT active.staged AND v.profile=active.profile
            ORDER BY c.filename,c.document_id,v.version_number DESC""", (user, user, user, profile)).fetchall()
    result = []
    for row in rows:
        key = str(row["version_id"])
        if row["shared"] and key not in current:
            continue
        if key in current:
            row["status"] = "active"
        elif key in upcoming:
            row["status"] = "scheduled"
        elif row["status"] in ("active", "superseded") and row["effective_until"] and row["effective_until"] <= now:
            row["status"] = "expired"
        elif row["status"] == "active":
            row["status"] = "unavailable"
        for field in ("effective_from", "effective_until"):
            if row[field]:
                row[field] = row[field].astimezone(UTC).date()
        row["source"] = Path(row.pop("raw_key")).name
        result.append(row)
    return result


class Validity(BaseModel):
    effective_from: date | None
    effective_until: date | None


def set_validity(db, user, version, dates):
    start, end = dates.effective_from, dates.effective_until
    if start and end and start >= end:
        raise HTTPException(422, "End date must be later than the start date.")
    db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", ("upload:" + str(user),))
    updated = db.execute("""UPDATE document_versions v SET effective_from=%s,effective_until=%s
        FROM document_catalog c WHERE c.document_id=v.document_id AND c.owner_id=%s
        AND v.version_id=%s AND v.profile=%s AND v.status IN ('active','superseded','pending')""",
        (datetime.combine(start, time.min, UTC) if start else None,
         datetime.combine(end, time.min, UTC) if end else None, user, version, settings.PROFILE))
    if not updated.rowcount:
        raise HTTPException(404, "Version not found.")


@router.put("/documents/versions/{version}/validity")
def validity(version: UUID, dates: Validity, user=Depends(current_user)):
    if not settings.TOKEN_INDEX:
        raise HTTPException(409, "Validity requires the local BGE profile.")
    with database.pool.connection() as db, db.transaction():
        set_validity(db, user, version, dates)
    answer_cache.invalidate(user)
    return {"updated": True}


class Authority(BaseModel):
    priority: Literal["primary", "reference"]


def set_authority(db, user, version, priority):
    updated = db.execute("""UPDATE document_versions v SET source_authority=%s
        FROM document_catalog c WHERE c.document_id=v.document_id AND c.owner_id=%s
        AND v.version_id=%s AND v.profile=%s AND v.status IN ('active','superseded','pending')""",
        (priority, user, version, settings.PROFILE))
    if not updated.rowcount:
        raise HTTPException(404, "Version not found.")


@router.put("/documents/versions/{version}/authority")
def authority(version: UUID, value: Authority, user=Depends(current_user)):
    if not settings.TOKEN_INDEX:
        raise HTTPException(409, "Priority requires the local BGE profile.")
    with database.pool.connection() as db, db.transaction():
        set_authority(db, user, version, value.priority)
    answer_cache.invalidate(user)
    return {"updated": True}


@router.post("/documents/versions/{version}/publish")
def publish_version(version: UUID, current: UUID, user=Depends(current_user)):
    from app.ingestion.publication import publish
    if not settings.TOKEN_INDEX:
        raise HTTPException(409, "Publication requires the local BGE profile.")
    try:
        with database.pool.connection() as db, db.transaction():
            number = publish(db, user, version, current)
    except (HTTPException, Unavailable):
        raise
    except Exception as exc:
        logfire.error("Version verification failed", kind=type(exc).__name__)
        raise HTTPException(503, "Could not verify the version. Refresh and retry.") from exc
    answer_cache.invalidate(user)
    return {"version": number, "status": "active"}


Audience = Literal["private", "everyone", "selected"]


class Sharing(BaseModel):
    visibility: Audience
    recipients: list[UUID] = []


def require_admin(db, user):
    if not db.execute("SELECT 1 FROM users WHERE id=%s AND is_admin", (user,)).fetchone():
        raise HTTPException(403, "Administrator access required.")
    if not settings.TOKEN_INDEX:
        raise HTTPException(409, "Sharing requires the local BGE profile.")


@router.get("/documents/recipients")
def recipients(user=Depends(current_user)):
    with database.pool.connection() as db:
        require_admin(db, user)
        return db.execute("SELECT id,username FROM users WHERE id<>%s ORDER BY username", (user,)).fetchall()


def validate_sharing(db, user, audience):
    require_admin(db, user)
    ids = set(audience.recipients)
    if (audience.visibility == "selected") != bool(ids) or user in ids:
        raise HTTPException(422, "Choose other users only for selected access.")
    if ids and db.execute("SELECT count(*) AS n FROM users WHERE id=ANY(%s::uuid[])",
                          (list(ids),)).fetchone()["n"] != len(ids):
        raise HTTPException(422, "Refresh and select existing users.")


def set_sharing(db, user, document, audience):
    validate_sharing(db, user, audience)
    updated = db.execute("""UPDATE document_catalog SET visibility=%s
                          WHERE document_id=%s AND owner_id=%s""", (audience.visibility, document, user))
    if not updated.rowcount:
        raise HTTPException(404, "Document not found.")
    db.execute("DELETE FROM document_recipients WHERE document_id=%s", (document,))
    if audience.recipients:
        db.execute("""INSERT INTO document_recipients(document_id,user_id)
                      SELECT %s,unnest(%s::uuid[])""", (document, list(set(audience.recipients))))


@router.put("/documents/{document}/sharing")
def sharing(document: UUID, audience: Sharing, user=Depends(current_user)):
    with database.pool.connection() as db, db.transaction():
        set_sharing(db, user, document, audience)
    return {"updated": True}


@router.post("/documents")
def upload(file: UploadFile, user=Depends(current_user), choice: str | None = None,
           visibility: Annotated[Audience, Form()] = "private",
           recipients: Annotated[list[UUID] | None, Form()] = None):
    audience = Sharing(visibility=visibility, recipients=recipients or [])
    if visibility != "private" or recipients:
        with database.pool.connection() as db:
            validate_sharing(db, user, audience)
    name = file.filename or ""
    ext = Path(name).suffix.lower()
    if (not name or len(name) > 110 or issue(name) or re.search(r'[<>:"/\\|?*\x00-\x1f]', name)
            or Path(name).is_reserved() or ext not in EXTENSIONS):
        raise HTTPException(400, "Use a valid PDF, DOCX, PPTX, HTML, TXT, Markdown or CSV filename.")
    content = file.file.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        raise HTTPException(413, "Maximum file size is 10 MB.")
    if not content:
        raise HTTPException(422, "The file is empty.")
    workspace = workspace_key(user)
    digest = hashlib.sha256(content).hexdigest()
    folder = f"uploads/{workspace}/{digest[:16]}"
    root = Path("storage/processed/uploads") / workspace
    if not settings.TOKEN_INDEX and any(
            p.parent.name != digest[:16] and p.name.casefold() == f"{name}.json".casefold()
            for p in root.glob("*/*.json")):
        raise HTTPException(409, "A different file already uses this name. Rename the new file before uploading.")
    with logfire.span("Ingest uploaded document", extension=ext, size_bytes=len(content)):
        try:
            with TemporaryDirectory() as temp:
                path = Path(temp) / name
                path.write_bytes(content)
                if ext in (".docx", ".pptx"):
                    with ZipFile(path) as archive:
                        if sum(item.file_size for item in archive.infolist()) > 64 * 1024 * 1024:
                            raise HTTPException(413, "Expanded document exceeds 64 MB.")
                if settings.TOKEN_INDEX:
                    with database.pool.connection() as db, db.transaction():
                        result = classify_upload(db, user, name, digest, path, workspace, choice)
                        # Revisions inherit access. A duplicate must never publish an existing file.
                        if result["action"] == "new" and visibility != "private":
                            set_sharing(db, user, result["document_id"], audience)
                    if result["action"] == "new":
                        answer_cache.invalidate(user)
                    logfire.info("Upload classified", action=result["action"], version=result["version"])
                    return result
                count = process_file(str(path), name, folder, workspace=workspace)
        except (HTTPException, Unavailable):
            raise
        except ValueError as error:
            raise HTTPException(422, "Check the document format and remove credentials, sensitive details or unsafe instructions.") from error
        except Exception as error:
            logfire.error("Document processing failed", kind=type(error).__name__)
            raise HTTPException(422, "Could not parse or index the document. Check the format and Qdrant.") from error
        if not count:
            raise HTTPException(422, "No readable text found. Scanned PDFs require OCR.")
        database.uploaded(user, name, count)
        answer_cache.invalidate(user)
        return {"name": name, "chunks": count}
