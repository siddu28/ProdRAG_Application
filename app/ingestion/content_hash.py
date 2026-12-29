"""Versioned, whole-document text fingerprints for the local upload catalog."""
from hashlib import sha256
from pathlib import Path
import re
import unicodedata


# Prefer a missed duplicate over silently dropping whitespace-sensitive edits.
STRUCTURE = re.compile(
    r"[\t|{}<>;=\x00\x60]|^[ ]+(?=\S)|^ *(?:[-*+#>$]|[0-9]+[.)] )"
    r"|^[\w.-]+[ ]*:|^[^\n]*:[ ]*$|[()[\]\\]|[\"']{3}",
    re.MULTILINE,
)
COLUMNS = re.compile(r"(?<=\S) {2,}(?=\S)")


def normalized_hash(path: Path, extracted: str) -> str | None:
    """Hash original text only. Neither the canonical string nor raw PII goes to logs."""
    ext = path.suffix.lower()
    if ext in {".md", ".csv", ".html", ".htm", ".txt"}:
        # The normal loaders can strip HTML indentation or discard undecodable bytes.
        try:
            extracted = path.read_bytes().decode("utf-8-sig")
        except UnicodeDecodeError:
            return None
    if not extracted or not extracted.strip():
        return None
    text = extracted.replace("\r\n", "\n").replace("\r", "\n")
    mode = "literal"
    if ext in {".txt", ".pdf", ".docx", ".pptx"} and not STRUCTURE.search(text):
        # Repeated aligned fields on several lines may be a plain text table.
        if sum(bool(COLUMNS.search(line)) for line in text.splitlines()) < 2:
            mode = "prose"
            text = " ".join(unicodedata.normalize("NFC", text).split())
    # Different extraction formats and policies must not match accidentally.
    return sha256(f"v1\0{ext}\0{mode}\0{text}".encode("utf-8")).hexdigest()


def backfill(db):
    """Run once after the additive schema migration. Never derive hashes from masked chunks."""
    from app.ingestion.processor import extract_text

    rows = db.execute("""SELECT version_id, raw_key, version_number, content_hash FROM document_versions
                         WHERE normalized_content_hash IS NULL AND status <> 'failed'""").fetchall()
    updated = 0
    for row in rows:
        root = Path("storage/staged/raw" if row["version_number"] > 1 else "storage/raw").resolve()
        path = (root / row["raw_key"]).resolve()
        path.relative_to(root)
        if sha256(path.read_bytes()).hexdigest() != row["content_hash"]:
            raise ValueError("Original file differs from the recorded upload. Backfill cancelled.")
        digest = normalized_hash(path, extract_text(str(path), path.name))
        if digest:
            updated += db.execute("""UPDATE document_versions SET normalized_content_hash=%s
                                   WHERE version_id=%s AND normalized_content_hash IS NULL""",
                                  (digest, row["version_id"])).rowcount
    return len(rows), updated


if __name__ == "__main__":
    from app.config import settings
    from app.services.database import pool

    if not settings.LOCAL_RAG or not settings.TOKEN_INDEX:
        raise SystemExit("Requires local bge256_v1 configuration")
    with pool, pool.connection() as db, db.transaction():
        db.execute(Path(__file__).with_name("document_catalog.sql").read_text(encoding="utf8"),
                   prepare=False)
        scanned, updated = backfill(db)
    print(f"Missing hashes: {scanned}, populated: {updated}, skipped: {scanned - updated}")

