import hashlib
from datetime import UTC, date, datetime, time
from pydantic import AwareDatetime, BaseModel
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from uuid import UUID
from typing import Annotated, Literal
from app.accounts import current_user
from app.config import settings
from app.guardrails.frameworks import issue, Unavailable
from app.services import audit, database, limits
from app.ingestion.file_security import MAX_BYTES, MIME, check_mime

from fastapi import APIRouter, Depends, HTTPException, UploadFile, Form
import logfire

from app.ingestion.processor import process_file
from app.ingestion.versioning import classify_upload
from app.ingestion.version_reports import ComparisonRequest, report
from app.services import answer_cache

router = APIRouter()
EXTENSIONS = set(MIME)


def workspace_key(value):
    return hashlib.sha256(str(value).encode()).hexdigest()[:24] if value else ""


@router.post("/documents/versions/compare")
def compare_versions(data: ComparisonRequest, user=Depends(current_user)):
    audit.annotate(resource=str(data.incoming), previous=str(data.previous))
    with database.pool.connection() as db, db.transaction():
        with logfire.span("Compare document versions"):
            result = report(db, user, data)
            audit.annotate(cached=result["cached"], reviewed=result["reviewed"])
            return result


@router.get("/documents/versions")
def versions(user=Depends(current_user)):
    if not settings.TOKEN_INDEX:
        return []
    with database.pool.connection() as db:
        database.require_permission(db, user, "documents.read")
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
                    ARRAY(SELECT d.department_id FROM document_departments d
                          WHERE d.document_id=c.document_id AND c.owner_id=%s) AS departments,
                    ARRAY(SELECT d.name FROM document_departments dd JOIN departments d ON d.id=dd.department_id
                          WHERE dd.document_id=c.document_id AND c.owner_id=%s ORDER BY d.name) AS department_names,
                    c.access_from,c.access_until, v.staged,
                    review.id AS review_id,review.state AS review_state,
                    review.note AS review_note,review.reviewer_id,
                    CASE WHEN c.access_until <= statement_timestamp() THEN 'expired'
                         WHEN c.access_from > statement_timestamp() THEN 'scheduled'
                         ELSE 'open' END AS access_status,
                    v.version_id,v.version_number,v.chunks,v.status,
                    v.effective_from,v.effective_until,v.source_authority,
                    v.raw_key,active.version_id AS current_id
            FROM accessible_documents(%s) c JOIN document_versions v USING(document_id)
            JOIN document_versions active ON active.document_id=c.document_id AND active.status='active'
            LEFT JOIN LATERAL (SELECT id,state,note,reviewer_id FROM document_reviews
                 WHERE version_id=v.version_id AND c.owner_id=%s
                 ORDER BY submitted_at DESC LIMIT 1) review ON true
            WHERE active.profile=%s AND NOT active.staged AND v.profile=active.profile
            ORDER BY c.filename,c.document_id,v.version_number DESC""", (user, user, user, user, user, user, profile)).fetchall()
    result = []
    for row in rows:
        key = str(row["version_id"])
        if row["shared"] and key not in current:
            continue
        if row["review_state"] == "rejected":
            row["status"] = "rejected"
        elif key in current:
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
    database.require_permission(db, user, "documents.publish")
    start, end = dates.effective_from, dates.effective_until
    if start and end and start >= end:
        raise HTTPException(422, "End date must be later than the start date.")
    db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", ("upload:" + str(user),))
    updated = db.execute("""UPDATE document_versions v SET effective_from=%s,effective_until=%s
        FROM document_catalog c WHERE c.document_id=v.document_id AND c.owner_id=%s
        AND NOT EXISTS (SELECT FROM document_reviews r WHERE r.version_id=v.version_id AND r.state='pending')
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
        audit.annotate(effective_from=dates.effective_from.isoformat() if dates.effective_from else None,
                       effective_until=dates.effective_until.isoformat() if dates.effective_until else None)
    answer_cache.invalidate(user)
    return {"updated": True}


class Authority(BaseModel):
    priority: Literal["primary", "reference"]


def set_authority(db, user, version, priority):
    database.require_permission(db, user, "documents.publish")
    db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", ("upload:" + str(user),))
    updated = db.execute("""UPDATE document_versions v SET source_authority=%s
        FROM document_catalog c WHERE c.document_id=v.document_id AND c.owner_id=%s
        AND NOT EXISTS (SELECT FROM document_reviews r WHERE r.version_id=v.version_id AND r.state='pending')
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
        audit.annotate(priority=value.priority)
    answer_cache.invalidate(user)
    return {"updated": True}


@router.post("/documents/versions/{version}/publish")
def publish_version(version: UUID, current: UUID, user=Depends(current_user)):
    from app.ingestion.publication import publish
    if not settings.TOKEN_INDEX:
        raise HTTPException(409, "Publication requires the local BGE profile.")
    try:
        with database.pool.connection() as db, db.transaction():
            database.require_permission(db, user, "documents.publish")
            number = publish(db, user, version, current)
    except (HTTPException, Unavailable):
        raise
    except Exception as exc:
        logfire.error("Version verification failed", kind=type(exc).__name__)
        raise HTTPException(503, "Could not verify the version. Refresh and retry.") from exc
    answer_cache.invalidate(user)
    audit.annotate(version=number, previous_version=str(current))
    return {"version": number, "status": "active"}


Audience = Literal["private", "everyone", "selected", "departments"]


class Sharing(BaseModel):
    visibility: Audience
    recipients: list[UUID] = []
    departments: list[UUID] = []
    access_from: AwareDatetime | None = None
    access_until: AwareDatetime | None = None


def require_sharing(db, user, permission="documents.share"):
    database.require_permission(db, user, permission)
    if not settings.TOKEN_INDEX:
        raise HTTPException(409, "Sharing requires the local BGE profile.")


@router.get("/documents/recipients")
def recipients(user=Depends(current_user)):
    with database.pool.connection() as db:
        require_sharing(db, user)
        return db.execute("SELECT id,username FROM users WHERE is_active AND id<>%s ORDER BY username", (user,)).fetchall()


@router.get("/documents/departments")
def shareable_departments(user=Depends(current_user)):
    with database.pool.connection() as db:
        require_sharing(db, user, "departments.share")
        return db.execute("""SELECT department_id AS id,name FROM shareable_departments
                             WHERE user_id=%s ORDER BY name""", (user,)).fetchall()


def validate_sharing(db, user, audience):
    start, end = audience.access_from, audience.access_until
    if start and end and start >= end:
        raise HTTPException(422, "Access must end after it begins.")
    if end and end <= datetime.now(UTC):
        raise HTTPException(422, "Choose a future expiration time.")
    if audience.visibility == "private" and (start or end):
        raise HTTPException(422, "Private documents do not need sharing dates.")
    if audience.visibility == "departments":
        require_sharing(db, user, "departments.share")
        groups = set(audience.departments)
        if not groups or audience.recipients:
            raise HTTPException(422, "Select one or more departments only.")
        available = db.execute("""SELECT count(*) AS n FROM shareable_departments
                                  WHERE user_id=%s AND department_id=ANY(%s::uuid[])""",
                               (user, list(groups))).fetchone()["n"]
        if available != len(groups):
            raise HTTPException(403, "You cannot share with those departments.")
        return
    if audience.visibility == "private":
        if audience.departments or audience.recipients:
            raise HTTPException(422, "Private documents cannot have recipients.")
        # A publisher can always withdraw their own document.
        database.require_permission(db, user, "documents.upload")
        return
    require_sharing(db, user)
    if audience.departments:
        raise HTTPException(422, "Choose departments only for department access.")
    ids = set(audience.recipients)
    if (audience.visibility == "selected") != bool(ids) or user in ids:
        raise HTTPException(422, "Choose other users only for selected access.")
    if ids and db.execute("SELECT count(*) AS n FROM users WHERE is_active AND id=ANY(%s::uuid[])",
                          (list(ids),)).fetchone()["n"] != len(ids):
        raise HTTPException(422, "Refresh and select existing users.")


def set_sharing(db, user, document, audience):
    db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", ("upload:" + str(user),))
    validate_sharing(db, user, audience)
    audit.annotate(visibility=audience.visibility, recipients=sorted(map(str, audience.recipients)),
                   departments=sorted(map(str, audience.departments)),
                   access_from=audience.access_from.isoformat() if audience.access_from else None,
                   access_until=audience.access_until.isoformat() if audience.access_until else None)
    updated = db.execute("""UPDATE document_catalog SET visibility=%s,access_from=%s,access_until=%s
                          WHERE document_id=%s AND owner_id=%s""", (audience.visibility, audience.access_from, audience.access_until, document, user))
    if not updated.rowcount:
        raise HTTPException(404, "Document not found.")
    db.execute("DELETE FROM document_recipients WHERE document_id=%s", (document,))
    db.execute("DELETE FROM document_departments WHERE document_id=%s", (document,))
    if audience.departments:
        db.execute("""INSERT INTO document_departments(document_id,department_id)
                      SELECT %s,unnest(%s::uuid[])""", (document, list(set(audience.departments))))
    if audience.recipients:
        db.execute("""INSERT INTO document_recipients(document_id,user_id)
                      SELECT %s,unnest(%s::uuid[])""", (document, list(set(audience.recipients))))


@router.put("/documents/{document}/sharing")
def sharing(document: UUID, audience: Sharing, user=Depends(current_user)):
    with database.pool.connection() as db, db.transaction():
        set_sharing(db, user, document, audience)
    return {"updated": True}


def upload_slot(user=Depends(current_user)):
    with limits.admission("upload", user):
        yield user


@router.post("/documents")
def upload(file: UploadFile, user=Depends(upload_slot), choice: str | None = None,
           visibility: Annotated[Audience, Form()] = "private",
           recipients: Annotated[list[UUID] | None, Form()] = None,
           departments: Annotated[list[UUID] | None, Form()] = None,
           access_from: Annotated[AwareDatetime | None, Form()] = None,
           access_until: Annotated[AwareDatetime | None, Form()] = None):
    audience = Sharing(visibility=visibility, recipients=recipients or [], departments=departments or [],
                       access_from=access_from, access_until=access_until)
    with database.pool.connection() as db:
        database.require_permission(db, user, "documents.upload")
        if visibility != "private" or recipients or departments or access_from or access_until:
            validate_sharing(db, user, audience)
    name = file.filename or ""
    ext = Path(name).suffix.lower()
    if (not name or len(name) > 110 or issue(name) or re.search(r'[<>:"/\\|?*\x00-\x1f]', name)
            or Path(name).is_reserved() or ext not in EXTENSIONS):
        raise HTTPException(400, "Use a valid PDF, DOCX, PPTX, HTML, TXT, Markdown or CSV filename.")
    check_mime(ext, file.content_type)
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
                if settings.TOKEN_INDEX:
                    with database.pool.connection() as db, db.transaction():
                        result = classify_upload(db, user, name, digest, path, workspace, choice, audience)
                        # Revisions inherit access. A duplicate must never publish an existing file.
                        if result["action"] == "new" and visibility != "private":
                            set_sharing(db, user, result["document_id"], audience)
                    if result["action"] == "new":
                        answer_cache.invalidate(user)
                    audit.annotate(resource=result.get("document_id"), classification=result["action"],
                                   comparison=result.get("comparison", {}).get("classification", result.get("match")),
                                   version=result["version"])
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
