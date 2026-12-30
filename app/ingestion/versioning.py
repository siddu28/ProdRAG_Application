"""Private BGE upload classification. A proposed revision never changes search visibility."""
from hashlib import sha256
import json
import re
from pathlib import Path
from uuid import uuid4

import logfire
import numpy as np
from fastapi import HTTPException

from app.config import settings
from app.ingestion.content_hash import normalized_hash
from app.services import database
from app.services.retrieval.embedding import embed_texts

VERSION = re.compile(r"(?:^|[\s_.-])(?:v|version|rev|revision)[\s_.-]*(\d+(?:\.\d+)*)$", re.I)
IDENTIFIER = re.compile(r"(?im)^\s*(?:document|policy)\s+(?:id|number)\s*[:#]\s*([\w.-]{3,64})\s*$")
TITLE = re.compile(r"(?im)^[ \t]*(?:title:[ \t]*|#[ \t]+)([^\r\n]{5,120})$")
REVIEW_SIMILARITY = 0.90


def filename_key(name):
    stem = Path(name).stem.casefold()
    match = VERSION.search(stem)
    version = tuple(map(int, match[1].split("."))) if match else None
    title = " ".join(re.findall(r"[^\W_]+", VERSION.sub("", stem)))
    return title, version


def sample(chunks):
    return "\n".join(chunks[i][:450] for i in sorted({0, len(chunks)//2, len(chunks)-1}))


def evidence(name, text, previous, prior_text, similarity):
    title, label = filename_key(name)
    old_title, old_label = filename_key(previous)
    identifier, prior_id = IDENTIFIER.search(text), IDENTIFIER.search(prior_text)
    if identifier and prior_id and identifier[1].casefold() != prior_id[1].casefold():
        return ("different document IDs" if title == old_title else None), False
    if label and old_label and label < old_label and title == old_title:
        return "older filename version", False
    if identifier and prior_id:
        return "same document ID", True
    if name.casefold() == previous.casefold():
        return "same filename", True
    if title and title == old_title:
        if label and old_label and label > old_label:
            return "higher filename version", True
        return "similar filename", False
    header, old_header = TITLE.search(text), TITLE.search(prior_text)
    if header and old_header and header[1].strip().casefold() == old_header[1].strip().casefold():
        return "same title", False
    if similarity >= REVIEW_SIMILARITY:
        return "similar content", False
    return None, False


def candidates(name, chunks, rows):
    if not rows:
        return []
    texts = [sample(chunks)]
    workspace = sha256(str(rows[0]["owner_id"]).encode()).hexdigest()[:24]
    for row in rows:
        base = Path("storage/staged" if row["version_number"] > 1 else "storage")
        root = (base / "processed" / settings.PROFILE / "uploads" / workspace).resolve()
        path = (base / "processed" / settings.PROFILE / (row["raw_key"] + ".json")).resolve()
        path.relative_to(root)
        texts.append(sample(json.loads(path.read_text(encoding="utf8"))["chunks"]))
    vectors = np.asarray(embed_texts(texts), dtype=float)
    vectors /= np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-12)
    matches = []
    for i, row in enumerate(rows, 1):
        score = float(vectors[0] @ vectors[i])
        reason, automatic = evidence(name, texts[0], Path(row["raw_key"]).name, texts[i], score)
        if name.casefold() == row["filename"].casefold() and reason is None:
            reason = "same original filename"
        if reason:
            matches.append(dict(name=row["filename"], target=str(row["version_id"]),
                                reason=reason, automatic=automatic, similarity=round(score, 3)))
    return sorted(matches, key=lambda m: (m["automatic"], m["similarity"]), reverse=True)


def decide(matches, choice):
    if choice == "separate":
        return None
    if choice:
        if any(m["target"] == choice for m in matches):
            return choice
        raise HTTPException(409, "The candidate changed. Process the file again.")
    if len(matches) == 1 and matches[0]["automatic"]:
        return matches[0]["target"]
    if matches:
        raise HTTPException(409, {"matches": matches})
    return None


def register(db, user, name, digest, text_digest, key, chunks, previous, version_id):
    if previous:
        document = previous["document_id"]
        number = previous["version_number"] + 1
    else:
        document = db.execute("""INSERT INTO document_catalog(owner_id,source_group,filename)
                                 VALUES (%s,'uploads',%s) RETURNING document_id""",
                              (user, name)).fetchone()["document_id"]
        number = 1
    db.execute("""INSERT INTO document_versions(version_id,document_id,version_number,
                  content_hash,normalized_content_hash,raw_key,chunks,profile,uploaded_at,supersedes,staged)
                  VALUES (%s,%s,%s,%s,%s,%s,%s,%s,now(),%s,%s)""",
               (version_id, document, number, digest, text_digest, key, len(chunks), settings.PROFILE,
                previous["version_id"] if previous else None, bool(previous)))
    return document, number


def find_duplicate(db, user, *, binary=None, normalized=None):
    duplicate = db.execute("""SELECT c.filename,v.chunks,v.version_number,v.staged,v.status
        FROM document_catalog c JOIN document_versions v USING(document_id)
        WHERE c.owner_id=%s AND (v.content_hash=%s OR v.normalized_content_hash=%s)
          AND v.status <> 'failed'
        ORDER BY v.staged, v.recorded_at DESC LIMIT 1""", (user, binary, normalized)).fetchone()
    if duplicate:
        return dict(action="duplicate", name=duplicate["filename"], chunks=duplicate["chunks"],
                    match="binary" if binary else "normalized",
                    version=duplicate["version_number"], staged=duplicate["staged"], status=duplicate["status"])


def classify_upload(db, user, name, digest, path, workspace, choice):
    from app.guardrails.frameworks import upload_text
    from app.ingestion.processor import extract_text, split_chunks, index_chunks

    # Serialize file decisions for one owner, including simultaneous renamed uploads.
    db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", ("upload:" + str(user),))
    duplicate = find_duplicate(db, user, binary=digest)
    if duplicate:
        return duplicate
    original = extract_text(str(path), name)
    if not original:
        raise HTTPException(422, "No readable text found. Scanned PDFs require OCR.")
    guarded = upload_text(original)
    with logfire.span("Check normalized document content"):
        text_digest = normalized_hash(path, original)
        if text_digest:
            duplicate = find_duplicate(db, user, normalized=text_digest)
            if duplicate:
                return duplicate

    rows = db.execute("""SELECT DISTINCT ON(c.document_id) c.owner_id,c.filename,c.document_id,
        v.version_id,v.version_number,v.raw_key,v.staged
        FROM document_catalog c JOIN document_versions v USING(document_id)
        WHERE c.owner_id=%s AND v.status <> 'failed'
        ORDER BY c.document_id,v.version_number DESC""", (user,)).fetchall()
    chunks = split_chunks(guarded)
    if not chunks:
        raise HTTPException(422, "No readable text found. Scanned PDFs require OCR.")
    with logfire.span("Compare document identity", candidates=len(rows)):
        matches = candidates(name, chunks, rows)
        target = decide(matches, choice)
    previous = next((row for row in rows if str(row["version_id"]) == target), None)
    version_id = uuid4()
    if previous:
        database.require_permission(db, user, "documents.revise")
        folder = f"uploads/{workspace}/{version_id}"
        key = f"{folder}/{name}"
        raw = Path("storage/staged/raw") / key
        parsed = Path("storage/staged/processed") / settings.PROFILE / (key + ".json")
        raw.parent.mkdir(parents=True)
        parsed.parent.mkdir(parents=True)
        raw.write_bytes(path.read_bytes())
        parsed.write_text(json.dumps({"filename": name, "chunks": chunks, "source_type": folder}),
                          encoding="utf8")
    else:
        folder = f"uploads/{workspace}/{digest[:16]}"
        key = f"{folder}/{name}"
        root = Path("storage/processed") / settings.PROFILE / "uploads" / workspace
        if (any(row["filename"].casefold() == name.casefold() for row in rows)
                or any(p.name.casefold() == f"{name}.json".casefold() and p.parent.name != digest[:16]
                       for p in root.glob("*/*.json"))):
            raise HTTPException(409, "Use a different filename for a separate document.")
    document, number = register(db, user, name, digest, text_digest, key, chunks, previous, version_id)
    if not previous:
        from app.ingestion.publication import tags
        count = index_chunks(str(path), name, folder, workspace, chunks,
                             version=tags(document, version_id, number))
        if count != len(chunks):
            raise ValueError("Incomplete index")
        database.record_upload(db, user, name, count)
        db.execute("UPDATE document_versions SET status='active',published_at=now() WHERE version_id=%s",
                   (version_id,))
    return dict(action="revision" if previous else "new", name=previous["filename"] if previous else name,
                chunks=len(chunks), version=number, staged=bool(previous), document_id=document)

