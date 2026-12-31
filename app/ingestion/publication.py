"""Version publication. PostgreSQL selects the visible IDs after Qdrant read-back."""
from hashlib import sha256
import json
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from fastapi import HTTPException
import logfire
from qdrant_client import models

from app.config import settings
from app.services import database


def tags(document, version, number):
    return dict(document_id=str(document), version_id=str(version), version_number=number)


def visible_versions(db, user):
    from app.services.retrieval.temporal import plan
    _, groups = plan(db, user, "")
    return sorted(groups[0]) if groups else []


def collections():
    return list(dict.fromkeys([settings.DENSE_COLLECTION, settings.QDRANT_COLLECTION]))


def verify_points(client, points):
    expected = {p.id: p.payload for p in points}
    if not expected or len(expected) != len(points):
        raise RuntimeError("Invalid chunk IDs")
    for collection in collections():
        for start in range(0, len(points), 64):
            ids = [p.id for p in points[start:start+64]]
            records = client.retrieve(collection, ids=ids, with_payload=True, with_vectors=True)
            if {r.id for r in records} != set(ids):
                raise RuntimeError("Missing version points")
            for record in records:
                if any(record.payload.get(k) != v for k, v in expected[record.id].items()):
                    raise RuntimeError("Incorrect version payload")
                vector = record.vector
                if collection == settings.HYBRID_COLLECTION:
                    if not isinstance(vector, dict) or "bm25" not in vector:
                        raise RuntimeError("Missing sparse vector")
                    vector = vector.get("dense")
                if not vector or len(vector) != settings.VECTOR_SIZE:
                    raise RuntimeError("Missing dense vector")


def artifacts(row):
    # The original storage location stays immutable, even after a revision is published.
    base = Path("storage/staged" if row["version_number"] > 1 else "storage")
    key = row["raw_key"]
    folder, name = key.rsplit("/", 1)
    workspace = None
    if row["owner_id"]:
        workspace = sha256(str(row["owner_id"]).encode()).hexdigest()[:24]
        suffix = row["content_hash"][:16] if row["version_number"] == 1 else str(row["version_id"])
        if folder != f"uploads/{workspace}/{suffix}":
            raise ValueError("Incorrect artifact owner")
    elif folder not in ("true", "noisy"):
        raise ValueError("Invalid shared artifact")
    raw = (base / "raw" / key).resolve()
    parsed = (base / "processed" / row["profile"] / (key + ".json")).resolve()
    raw.relative_to((base / "raw").resolve())
    parsed.relative_to((base / "processed").resolve())
    raw.relative_to((base / "raw" / folder).resolve())
    parsed.relative_to((base / "processed" / row["profile"] / folder).resolve())
    if sha256(raw.read_bytes()).hexdigest() != row["content_hash"]:
        raise ValueError("Original changed")
    data = json.loads(parsed.read_text(encoding="utf8"))
    if data["filename"] != name or data["source_type"] != folder or len(data["chunks"]) != row["chunks"]:
        raise ValueError("Parsed artifact mismatch")
    return raw, folder, workspace, data["chunks"]


def expected_points(row):
    raw, folder, workspace, chunks = artifacts(row)
    metadata = tags(row["document_id"], row["version_id"], row["version_number"])
    return [models.PointStruct(id=str(uuid5(NAMESPACE_URL, f"{row['raw_key']}/{i}")),
            vector=[], payload=dict(metadata, chunk_index=i, source=raw.name, source_type=folder,
                                    workspace=workspace, text=text)) for i, text in enumerate(chunks)]


def publish(db, user, version, current):
    from app.ingestion.processor import index_chunks, prepare_chunks, qdrant_client

    db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", ("upload:" + str(user),))
    row = db.execute("""SELECT c.owner_id,c.filename,v.* FROM document_catalog c
        JOIN document_versions v USING(document_id) WHERE c.owner_id=%s AND v.version_id=%s
        AND v.profile=%s FOR UPDATE""", (user, version, settings.PROFILE)).fetchone()
    if not row:
        raise HTTPException(404, "Version not found.")
    if row["staged"] and not db.execute(
            "SELECT 1 FROM document_audiences WHERE document_id=%s AND audience=%s::text[]",
            (row["document_id"], row["staged_audience"])).fetchone():
        raise HTTPException(409, "The audience changed since staging. Restore the original audience before publishing.")
    if row["staged"] and db.execute("""SELECT FROM document_reviews WHERE version_id=%s
                                     AND state IN ('pending','rejected')""", (version,)).fetchone() is not None:
        raise HTTPException(409, "This revision cannot be published directly.")
    if row["status"] == "active":
        return row["version_number"]
    if row["status"] not in ("pending", "superseded") or (row["status"] == "pending" and not row["staged"]):
        raise HTTPException(409, "Version is unavailable for publication.")
    if row["effective_until"] and db.execute("SELECT %s <= clock_timestamp() AS expired",
                                            (row["effective_until"],)).fetchone()["expired"]:
        raise HTTPException(409, "This version has expired. Review its dates before publishing.")
    active = db.execute("""SELECT version_id FROM document_versions
        WHERE document_id=%s AND status='active' FOR UPDATE""", (row["document_id"],)).fetchone()
    if not active or active["version_id"] != current:
        raise HTTPException(409, "The active version changed. Refresh before publishing.")
    with logfire.span("Verify document revision", version=row["version_number"]):
        if row["staged"]:
            raw, folder, workspace, chunks = artifacts(row)
            if prepare_chunks(str(raw), raw.name, True) != chunks:
                raise ValueError("Guarded text changed since staging")
            index_chunks(str(raw), raw.name, folder, workspace, chunks, local_uri=raw.as_uri(),
                         version=tags(row["document_id"], version, row["version_number"]))
        else:
            verify_points(qdrant_client, expected_points(row))
    with logfire.span("Switch published document version"):
        db.execute("UPDATE document_versions SET status='superseded' WHERE version_id=%s", (current,))
        db.execute("""UPDATE document_versions SET staged=false,status='active',published_at=now()
                      WHERE version_id=%s""", (version,))
        database.record_upload(db, user, row["filename"], row["chunks"])
    return row["version_number"]


def migrate(db, client):
    """Label the verified baseline in place, preserving point IDs and vectors."""
    rows = db.execute("""SELECT c.owner_id,v.* FROM document_catalog c JOIN document_versions v
        USING(document_id) WHERE v.profile=%s AND v.version_number=1 AND NOT v.staged
        AND v.status='pending' FOR UPDATE""", (settings.PROFILE,)).fetchall()
    for row in rows:
        points = expected_points(row)
        for collection in collections():
            for start in range(0, len(points), 64):
                batch = points[start:start+64]
                existing = {r.id:r.payload for r in client.retrieve(
                    collection, ids=[p.id for p in batch], with_payload=True, with_vectors=False)}
                operations = []
                for point in batch:
                    old = existing.get(point.id, {})
                    keys = ("text", "workspace", "source", "source_type")
                    if any(old.get(k) != point.payload[k] for k in keys):
                        raise ValueError("Run the catalog audit before labeling mismatched data")
                    updates = {k: v for k, v in point.payload.items() if k not in keys}
                    if any(k in old and old[k] != v for k,v in updates.items()):
                        raise ValueError("Conflicting version metadata")
                    operations.append(models.SetPayloadOperation(
                        set_payload=models.SetPayload(payload=updates, points=[point.id])))
                client.batch_update_points(collection, update_operations=operations, wait=True)
        verify_points(client, points)
        db.execute("""UPDATE document_versions SET status='active',published_at=now()
                      WHERE version_id=%s""", (row["version_id"],))
    return len(rows)


if __name__ == "__main__":
    if not settings.LOCAL_RAG or not settings.TOKEN_INDEX:
        raise SystemExit("Requires the local BGE profile")
    from qdrant_client import QdrantClient
    client = QdrantClient(url=settings.QDRANT_URL)
    try:
        with database.pool, database.pool.connection() as db, db.transaction():
            db.execute(Path(__file__).with_name("document_catalog.sql").read_text(encoding="utf8"),
                       prepare=False)
            count = migrate(db, client)
        print("Verified and labeled baseline versions:", count)
    finally:
        client.close()
