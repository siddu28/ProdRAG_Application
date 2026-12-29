import os
from contextlib import chdir
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi import HTTPException

from app.ingestion.content_hash import normalized_hash
from app.ingestion.versioning import decide, evidence, filename_key


class ContentTests(unittest.TestCase):
    def test_prose(self):
        path = Path("Policy.pdf")
        digest = normalized_hash(path, "Employees receive 15 days of annual leave.")
        self.assertEqual(digest, normalized_hash(path, "Employees    receive 15 days\nof annual leave."))
        for changed in ("Employees receive 25 days of annual leave.",
                        "Employees receive 15 days of Annual leave.",
                        "Employees receive 15 days of annual leave!"):
            self.assertNotEqual(digest, normalized_hash(path, changed))
        self.assertIsNone(normalized_hash(path, " \n"))
        self.assertNotEqual(normalized_hash(path, "page one\n\npage two"),
                            normalized_hash(path, "page one\n\npage three"))

    def test_structured(self):
        pairs = [
            ("txt", "if valid:\n  run()", "if valid:\n    run()"),
            ("txt", "spec:\n  replicas: 2", "spec:\nreplicas: 2"),
            ("txt", "A  B\n1  2", "A B\n1 2"),
            ("md", "a  \nb", "a\nb"),
            ("csv", "A, B", "A,B"),
            ("html", "<pre>  a</pre>", "<pre>a</pre>"),
        ]
        for ext, first, second in pairs:
            path = Path("doc." + ext)
            with patch.object(Path, "read_bytes", side_effect=[first.encode(), second.encode()]):
                self.assertNotEqual(normalized_hash(path, first), normalized_hash(path, second))


class MatchTests(unittest.TestCase):
    def test_versions(self):
        self.assertEqual(filename_key("HR-Leave_policy_REV_2.10.pdf"), ("hr leave policy", (2, 10)))
        self.assertEqual(evidence("Rules_v10.txt", "", "Rules-v2.txt", "", .5),
                         ("higher filename version", True))
        self.assertFalse(evidence("Rules_v1.txt", "", "Rules_v2.txt", "", .99)[1])
        self.assertEqual(evidence("rules.txt", "", "rules.txt", "", .2), ("same filename", True))

    def test_ids(self):
        self.assertEqual(evidence("X", "Document ID: ABC", "Y", "Policy ID: abc", .2),
                         ("same document ID", True))
        self.assertFalse(evidence("X", "Document ID: abc", "X", "Document ID: xyz", 1)[1])
        self.assertEqual(evidence("X", "Title: HR Policy", "Y", "# HR Policy", .4),
                         ("same title", False))

    def test_review(self):
        matches = [{"target": "first", "automatic": True}, {"target": "second", "automatic": False}]
        self.assertIsNone(decide([], None))
        self.assertEqual(decide(matches[:1], None), "first")
        self.assertEqual(decide(matches, "second"), "second")
        self.assertIsNone(decide(matches, "separate"))
        for choice in [None, "foreign"]:
            with self.assertRaises(HTTPException) as error:
                decide(matches, choice)
            self.assertEqual(error.exception.status_code, 409)


@unittest.skipUnless(os.getenv("TEST_CATALOG_DB") == "1", "Requires local PostgreSQL and BGE")
class UploadTests(unittest.TestCase):
    def test_local_uploads(self):
        import psycopg
        from app.services.database import pool
        from app.ingestion import processor
        from app.ingestion.versioning import classify_upload
        from app.services.retrieval.embedding import get_embedding_model
        from app.services.retrieval.token_budget import tokenizer

        get_embedding_model()
        tokenizer()
        catalog = Path("app/ingestion/document_catalog.sql").read_text()
        a, b = uuid4(), uuid4()
        with psycopg.connect(**pool.kwargs) as db, db.transaction(force_rollback=True):
            schema = "test_uploads_" + uuid4().hex
            db.execute(f"CREATE SCHEMA {schema}")
            db.execute(f"SET LOCAL search_path TO {schema}")
            db.execute("CREATE TABLE users(id uuid PRIMARY KEY)")
            db.execute("INSERT INTO users VALUES (%s),(%s)", (a, b))
            db.execute("""CREATE TABLE documents(user_id uuid,filename text,chunks int,
                       revision uuid,updated_at timestamptz, PRIMARY KEY(user_id,filename))""")
            db.execute(catalog, prepare=False)

            def upload(owner, name, text, choice=None):
                path = Path(name)
                path.write_text(text, encoding="utf8")
                return classify_upload(db, owner, name, sha256(path.read_bytes()).hexdigest(), path,
                                       sha256(str(owner).encode()).hexdigest()[:24], choice)

            with (TemporaryDirectory() as tmp, chdir(tmp),
                  patch("app.guardrails.frameworks.upload_text", side_effect=lambda t: t) as scan,
                  patch.object(processor, "qdrant_client") as client,
                  patch.object(processor.settings, "HYBRID", False)):
                original = "Employees receive 15 days of annual paid leave every year."
                changed = original.replace("15", "20")
                self.assertEqual(upload(a, "HR_v1.txt", original)["action"], "new")
                self.assertEqual(upload(a, "copy.txt", original)["match"], "binary")
                self.assertEqual(scan.call_count, 1)
                with (patch.object(processor, "split_chunks", side_effect=AssertionError),
                      patch("app.ingestion.versioning.embed_texts", side_effect=AssertionError)):
                    spaced = original.replace("receive ", "receive   ").replace("days of", "days\nof")
                    self.assertEqual(upload(a, "renamed.txt", spaced)["match"], "normalized")
                self.assertEqual(scan.call_count, 2)
                self.assertEqual(upload(a, "HR_v2.txt", changed)["version"], 2)
                staged = upload(a, "copy.txt", changed.replace("20", " 20"))
                self.assertTrue(staged["staged"])
                self.assertEqual(staged["match"], "normalized")
                self.assertTrue(upload(a, "HR_v2.txt", changed + " Details follow.")["staged"])
                self.assertEqual(client.upsert.call_count, 1)
                similar = changed + " Details follow. See HR."
                with self.assertRaises(HTTPException) as review:
                    upload(a, "Handbook.txt", similar)
                match = review.exception.detail["matches"][0]
                self.assertEqual(match["reason"], "similar content")
                self.assertEqual(upload(a, "Handbook.txt", similar, match["target"])["version"], 4)
                self.assertEqual(upload(a, "Other.txt", similar + " Check.", "separate")["action"], "new")
                with self.assertRaises(HTTPException):
                    upload(b, "Private.txt", similar, match["target"])
                self.assertEqual(upload(b, "HR_v1.txt", original.replace("15", "  15"))["action"], "new")
                self.assertEqual(client.upsert.call_count, 3)
                self.assertEqual(db.execute("SELECT count(*) FROM documents").fetchone()["count"], 3)
                self.assertEqual(db.execute("""SELECT count(*) FROM document_versions
                    WHERE staged AND supersedes IS NOT NULL""").fetchone()["count"], 3)
                self.assertEqual(len(list(Path("storage/staged/raw").rglob("*.txt"))), 3)
                from app.ingestion.content_hash import backfill
                db.execute("UPDATE document_versions SET normalized_content_hash=NULL")
                self.assertEqual(backfill(db), (6, 6))
                self.assertEqual(backfill(db), (0, 0))
                self.assertEqual(upload(a, "again.txt", spaced)["match"], "normalized")
                scan.side_effect = lambda _: "Employee <NAME> receives 10 days."
                self.assertEqual(upload(b, "notes.txt", "Employee Alice receives 10 days.", "separate")["action"], "new")
                self.assertEqual(upload(b, "notes.txt", "Employee Barry receives 10 days.")["action"], "revision")

