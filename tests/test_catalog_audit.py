import json
import os
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from uuid import uuid4

from app.ingestion.catalog_audit import Entry, check_collection, inventory, seed


class InventoryTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        owner = uuid4()
        self.rows = [dict(user_id=owner, filename="test.txt", chunks=1)]
        self.workspace = sha256(str(owner).encode()).hexdigest()[:24]
        folder = f"uploads/{self.workspace}/{sha256(b'abc').hexdigest()[:16]}"
        raw = self.root / "raw" / folder / "test.txt"
        raw.parent.mkdir(parents=True)
        raw.write_bytes(b"abc")
        self.meta = self.root / "processed" / "test" / folder / "test.txt.json"
        self.meta.parent.mkdir(parents=True)
        self.meta.write_text(json.dumps(dict(source_type=folder, filename="test.txt", chunks=["abc"])))

    def test_private_owner_and_orphans(self):
        with self.assertRaises(ValueError):
            inventory(self.root, "test", [])
        self.meta.unlink()
        with self.assertRaises(ValueError):
            inventory(self.root, "test", self.rows)

    def test_point_mismatch_and_missing(self):
        entries, points = inventory(self.root, "test", self.rows)
        self.assertEqual(entries[0].owner, self.rows[0]["user_id"])
        key, record = next(iter(points.items()))
        fields = ("source_type", "source", "workspace", "text")
        point = SimpleNamespace(id=key, payload=dict(zip(fields, record)))
        batch = [point]
        client = SimpleNamespace(scroll=lambda *a, **kw: (batch, None))
        check_collection(client, "test", points)
        point.payload.pop("workspace")
        with self.assertRaises(ValueError):
            check_collection(client, "test", points)
        batch.clear()
        with self.assertRaises(ValueError):
            check_collection(client, "test", points)


@unittest.skipUnless(os.getenv("TEST_CATALOG_DB") == "1", "Requires local PostgreSQL")
class CatalogTests(unittest.TestCase):
    def test_seed_and_constraints(self):
        import psycopg
        from app.services.database import pool

        with psycopg.connect(**pool.kwargs) as db, db.transaction(force_rollback=True):
            schema = "test_catalog_" + uuid4().hex
            db.execute(f"CREATE SCHEMA {schema}")
            db.execute(f"SET LOCAL search_path TO {schema}")
            db.execute("CREATE TABLE users(id uuid PRIMARY KEY)")
            a, b = uuid4(), uuid4()
            db.execute("INSERT INTO users VALUES (%s),(%s)", (a, b))
            entries = [Entry("true/name", None, "a"*64, 1),
                       Entry("uploads/a/name", a, "b"*64, 1),
                       Entry("uploads/b/name", b, "b"*64, 1)]
            self.assertEqual(seed(db, entries, "test"), 3)
            self.assertEqual(seed(db, entries, "test"), 0)
            with self.assertRaises(ValueError), db.transaction():
                seed(db, [Entry("true/name", None, "c"*64, 1)], "test")
            db.execute("UPDATE document_versions SET status='active'")
            from app.ingestion.uploads import document_inventory
            from app.ingestion.publication import publish
            from app.config import settings
            from unittest.mock import patch
            from fastapi import HTTPException
            rows = document_inventory(db, a, "test")
            self.assertEqual(len(rows), 2)
            self.assertEqual({r["shared"] for r in rows}, {True, False})
            self.assertTrue(all("raw_key" not in r and "owner_id" not in r for r in rows))
            private = next(r for r in rows if not r["shared"])
            self.assertNotIn(private["version_id"], {r["version_id"] for r in document_inventory(db, b, "test")})
            shared = next(r for r in rows if r["shared"])
            with patch.object(settings, "PROFILE", "test"), self.assertRaises(HTTPException) as error, db.transaction():
                publish(db, a, shared["version_id"], shared["version_id"])
            self.assertEqual(error.exception.status_code, 404)
            for sql in [
                "UPDATE document_versions SET effective_from=now(), effective_until=now()",
                "UPDATE document_versions SET supersedes=version_id",
                """UPDATE document_versions SET supersedes=(SELECT version_id FROM
                   document_versions JOIN document_catalog USING(document_id) WHERE owner_id IS NULL)
                   WHERE raw_key='uploads/a/name'""",
                """INSERT INTO document_versions(document_id,version_number,content_hash,
                   raw_key,chunks,profile,status) SELECT document_id,2,content_hash,raw_key,
                   chunks,profile,'active' FROM document_versions""",
            ]:
                with self.assertRaises(psycopg.IntegrityError), db.transaction():
                    db.execute(sql)
            db.execute("DELETE FROM users WHERE id=%s", (a,))
            self.assertEqual(db.execute("SELECT count(*) FROM document_versions").fetchone()["count"], 2)
