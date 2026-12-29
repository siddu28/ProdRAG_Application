"""Scope document-derived memory and cache entries to the eligible evidence set."""
import hashlib
import json

from app.services.retrieval import temporal


def snapshot(db, user, groups=None):
    if groups is None:
        _, groups = temporal.plan(db, user, "")
    ids = sorted({vid for group in groups for vid in group})
    rows = db.execute("""SELECT v.version_id,c.document_id,c.owner_id IS NULL AS shared,
                         v.source_authority,v.effective_from,v.effective_until
                         FROM document_versions v JOIN document_catalog c USING(document_id)
                         WHERE v.version_id=ANY(%s::uuid[]) AND (c.owner_id=%s OR c.owner_id IS NULL)
                         AND NOT v.staged ORDER BY v.version_id""", (ids, user))
    meta = {str(r["version_id"]): dict(document=str(r["document_id"]), shared=r["shared"],
            authority=r["source_authority"], start=str(r["effective_from"]), end=str(r["effective_until"]))
            for r in rows}
    if set(meta) != set(ids):
        raise RuntimeError("Document visibility changed during retrieval")
    stamp = hashlib.sha256(json.dumps(meta, sort_keys=True, default=str).encode()).hexdigest()
    return stamp, meta


def stale(item, stamp):
    if item["kind"] != "episode":
        return False
    source = item.get("source_snapshot")
    if source:
        return source in ("unknown", "historical") or source != stamp
    # Manual document experiences saved before source tracking have unknown provenance.
    return item["body"].startswith("Question: ") and "\nAnswer: " in item["body"]


def current_items(items, stamp):
    return [item for item in items if not stale(item, stamp)]


def historical_items(items, stamp):
    """Explicit transcript recall may show the old answer with a warning."""
    return [dict(item, body="Historical answer. Verify against current documents before use.\n" + item["body"])
            if stale(item, stamp) else item for item in items]

