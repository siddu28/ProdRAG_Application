"""Check the local BGE corpus and optionally seed a pending version inventory."""
import argparse
from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
from uuid import UUID, NAMESPACE_URL, uuid5


@dataclass(frozen=True)
class Entry:
    key: str
    owner: UUID | None
    digest: str
    chunks: int

    @property
    def identity(self):
        path = Path(self.key)
        return self.owner, path.parts[0], path.name


def inventory(root, profile, uploads):
    """Derive ownership from PostgreSQL, never from a Qdrant claim alone."""
    private = {}
    for row in uploads:
        workspace = sha256(str(row["user_id"]).encode()).hexdigest()[:24]
        private[workspace, row["filename"]] = row["user_id"], row["chunks"]
    raw = root / "raw"
    parsed = root / "processed" / profile
    originals = {p.relative_to(raw).as_posix() for p in raw.rglob("*") if p.is_file()}
    metadata = {p.relative_to(parsed).with_suffix("").as_posix() for p in parsed.rglob("*.json")}
    if not originals or originals != metadata:
        raise ValueError(f"Originals {len(originals)}, missing JSON {len(originals - metadata)}, "
                         f"orphan JSON {len(metadata - originals)}")
    entries, expected = [], {}
    for key in sorted(originals):
        path = raw / key
        meta = parsed / (key + ".json")
        path.resolve().relative_to(raw.resolve())
        meta.resolve().relative_to(parsed.resolve())
        data = json.loads(meta.read_text(encoding="utf-8"))
        folder, name = key.rsplit("/", 1)
        chunks = data["chunks"]
        if (data["filename"] != name or data["source_type"] != folder
                or not isinstance(chunks, list) or not chunks):
            raise ValueError("Invalid processed metadata")
        digest = sha256(path.read_bytes()).hexdigest()
        owner = workspace = None
        if folder not in ("true", "noisy"):
            parts = folder.split("/")
            if len(parts) != 3 or parts[0] != "uploads" or parts[2] != digest[:16]:
                raise ValueError("Unrecognized source or upload digest mismatch")
            workspace = parts[1]
            owner, count = private.pop((workspace, name), (None, None))
            if not owner or count != len(chunks):
                raise ValueError("Private source lacks matching owner and chunk count")
        entries.append(Entry(key, owner, digest, len(chunks)))
        for i, text in enumerate(chunks):
            point = str(uuid5(NAMESPACE_URL, f"{key}/{i}"))
            expected[point] = (folder, name, workspace, text)
    if private:
        raise ValueError("PostgreSQL uploads missing from raw corpus")
    return entries, expected


def check_collection(client, collection, expected):
    unseen = set(expected)
    offset = None
    while True:
        points, offset = client.scroll(collection, offset=offset, limit=128, with_vectors=False,
                                       with_payload=["source_type", "source", "workspace", "text"])
        for point in points:
            p = point.payload
            record = (p["source_type"], p["source"], p.get("workspace"), p["text"])
            if point.id not in unseen or record != expected[point.id]:
                raise ValueError(f"{collection} has unexpected or inconsistent points")
            unseen.remove(point.id)
        if offset is None:
            break
    if unseen:
        raise ValueError(f"{collection} missing {len(unseen)} points")


def seed(db, entries, profile):
    """Only import a baseline. Never replace an existing version or infer freshness."""
    db.execute(Path(__file__).with_name("document_catalog.sql").read_text(encoding="utf-8"),
               prepare=False)
    inserted = 0
    for item in entries:
        db.execute("""INSERT INTO document_catalog(owner_id,source_group,filename)
                      VALUES (%s,%s,%s) ON CONFLICT DO NOTHING""", item.identity)
        doc = db.execute("""SELECT document_id FROM document_catalog
                          WHERE owner_id IS NOT DISTINCT FROM %s AND source_group=%s AND filename=%s
                          FOR UPDATE""", item.identity).fetchone()["document_id"]
        version = db.execute("""SELECT content_hash, raw_key, chunks, profile FROM document_versions
                               WHERE document_id=%s AND version_number=1 AND NOT staged""",
                             (doc,)).fetchone()
        values = (item.digest, item.key, item.chunks, profile)
        if version:
            if tuple(version.values()) != values:
                raise ValueError("Catalog differs from disk. Resolve changes through versioning.")
            continue
        db.execute("""INSERT INTO document_versions
                      (document_id, version_number, content_hash, raw_key, chunks, profile)
                      VALUES (%s,1,%s,%s,%s,%s)""", (doc, *values))
        inserted += 1
    return inserted


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", action="store_true", help="Create and populate the catalog")
    args = parser.parse_args()
    from app.config import settings
    if not settings.LOCAL_RAG or not settings.TOKEN_INDEX:
        parser.error("Requires local bge256_v1 configuration")
    from app.services.database import pool
    from qdrant_client import QdrantClient

    with pool, pool.connection() as db, db.transaction():
        if not args.seed:
            db.execute("SET TRANSACTION READ ONLY")
        catalog = db.execute("SELECT to_regclass('document_versions') AS found").fetchone()["found"]
        if catalog:
            # The legacy list tracks the active count, but storage/raw holds the baseline.
            uploads = db.execute("""SELECT d.user_id,d.filename,coalesce(v.chunks,d.chunks) AS chunks
                FROM documents d LEFT JOIN document_catalog c ON c.owner_id=d.user_id AND c.filename=d.filename
                LEFT JOIN document_versions v ON v.document_id=c.document_id AND v.version_number=1""").fetchall()
        else:
            uploads = db.execute("SELECT user_id,filename,chunks FROM documents").fetchall()
        entries, expected = inventory(Path("storage"), settings.PROFILE, uploads)
        for group in ("true", "noisy", "uploads"):
            rows = [e for e in entries if e.identity[1] == group]
            print(group, len(rows), "files,", sum(e.chunks for e in rows), "chunks")
        hashes = Counter((e.owner, e.digest) for e in entries)
        print("Same-owner duplicate groups:", sum(n > 1 for n in hashes.values()))
        client = QdrantClient(url=settings.QDRANT_URL)
        try:
            if catalog:
                from app.ingestion.publication import expected_points, verify_points
                for row in db.execute("""SELECT c.owner_id,v.* FROM document_versions v
                    JOIN document_catalog c USING(document_id) WHERE NOT v.staged
                    AND v.status IN ('active','superseded') AND v.profile=%s""", (settings.PROFILE,)):
                    points = expected_points(row)
                    verify_points(client, points)
                    for point in points:
                        p = point.payload
                        expected[point.id] = (p["source_type"], p["source"], p.get("workspace"), p["text"])
            for name in dict.fromkeys([settings.DENSE_COLLECTION, settings.QDRANT_COLLECTION]):
                check_collection(client, name, expected)
                print(name, len(expected), "verified points")
        finally:
            client.close()
        if args.seed:
            inserted = seed(db, entries, settings.PROFILE)
    if args.seed:
        print("Pending versions added:", inserted)


if __name__ == "__main__":
    main()
