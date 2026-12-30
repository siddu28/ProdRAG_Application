"""Scope document-derived memory and cache entries to the eligible evidence set."""
import hashlib
import json

from app.services.retrieval import temporal


def snapshot(db, user, groups=None):
    if groups is None:
        _, groups = temporal.plan(db, user, "")
    ids = sorted({vid for group in groups for vid in group})
    rows = db.execute("""SELECT v.version_id,c.document_id,c.owner_id IS DISTINCT FROM %s AS shared,
                         v.source_authority,v.effective_from,v.effective_until
                         FROM document_versions v JOIN accessible_documents(%s) c USING(document_id)
                         WHERE v.version_id=ANY(%s::uuid[])
                         AND NOT v.staged ORDER BY v.version_id""", (user, user, ids))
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



HIDDEN = "This answer is hidden because its source access can no longer be verified."


def document_scope(meta):
    # Follow-ups can use earlier turns and episodes, not just the final cited chunks.
    return sorted({row["document"] for row in meta.values()})


def accessible_ids(db, user):
    return {str(row["document_id"]) for row in db.execute(
        "SELECT document_id FROM accessible_documents(%s)", (user,))}


def transcript(db, user, rows):
    """Keep the original record server-side. Never return restricted metadata or chunks."""
    visible = None
    stamp = None
    hidden = 0
    for row in rows:
        meta = row["metadata"]
        scope = meta.pop("_document_scope", None)
        if row["role"] != "assistant":
            continue
        if scope:
            if visible is None:
                visible = accessible_ids(db, user)
            allowed = set(scope).issubset(visible)
        elif (meta.get("source_snapshot") or meta.get("sources") or meta.get("reference_note")
              or meta.get("conflict") or meta.get("cache")
              or meta.get("status") in {"Saved experiences", "Source conflict", "Primary source"}
              or row["content"].startswith("Matching saved experiences")):
            # Legacy records have no document IDs. Only an identical evidence set proves access.
            if stamp is None:
                stamp, _ = snapshot(db, user)
            allowed = meta.get("source_snapshot") == stamp
        else:
            continue
        if not allowed:
            row.update(content=HIDDEN, metadata={"status": "Restricted", "sources": []})
            hidden += 1
    return hidden
