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
        from app.services.retrieval import hybrid, qdrant_service
        from app.ingestion.publication import publish, visible_versions
        from qdrant_client import QdrantClient, models
        from app.config import settings

        get_embedding_model()
        tokenizer()
        hybrid.encoder()
        memory = QdrantClient(":memory:")
        self.addCleanup(memory.close)
        dense = models.VectorParams(size=384, distance=models.Distance.COSINE)
        memory.create_collection(settings.DENSE_COLLECTION, vectors_config=dense)
        memory.create_collection(settings.HYBRID_COLLECTION, vectors_config={"dense": dense},
                                 sparse_vectors_config={"bm25": models.SparseVectorParams(modifier=models.Modifier.IDF)})
        catalog = Path("app/ingestion/document_catalog.sql").read_text()
        a, b = uuid4(), uuid4()
        with psycopg.connect(**pool.kwargs) as db, db.transaction(force_rollback=True):
            schema = "test_uploads_" + uuid4().hex
            db.execute(f"CREATE SCHEMA {schema}")
            db.execute(f"SET LOCAL search_path TO {schema}")
            db.execute("CREATE TABLE users(id uuid PRIMARY KEY,username text)")
            db.execute("INSERT INTO users VALUES (%s),(%s)", (a, b))
            db.execute("""CREATE TABLE documents(user_id uuid,filename text,chunks int,
                       revision uuid,updated_at timestamptz, PRIMARY KEY(user_id,filename))""")
            db.execute(catalog, prepare=False)

            def upload(owner, name, text, choice=None, audience=None):
                path = Path(name)
                path.write_text(text, encoding="utf8")
                return classify_upload(db, owner, name, sha256(path.read_bytes()).hexdigest(), path,
                                       sha256(str(owner).encode()).hexdigest()[:24], choice, audience)

            with (TemporaryDirectory() as tmp, chdir(tmp),
                  patch("app.guardrails.frameworks.upload_text", side_effect=lambda t: t) as scan,
                  patch.object(processor, "qdrant_client", wraps=memory) as client,
                  patch.object(qdrant_service, "client", memory),
                  patch.object(settings, "HYBRID", True),
                  patch.object(settings, "QDRANT_COLLECTION", settings.HYBRID_COLLECTION)):
                original = "Employees receive 15 days of annual paid leave every year."
                changed = original.replace("15", "20")
                with self.assertRaises(HTTPException) as rejected:
                    upload(a, "renamed.pdf", original)
                self.assertEqual(rejected.exception.status_code, 422)
                self.assertEqual(db.execute("SELECT count(*) AS n FROM document_versions").fetchone()["n"], 0)
                self.assertFalse(Path("storage/raw").exists())
                client.upsert.assert_not_called()
                self.assertEqual(upload(a, "HR_v1.txt", original)["action"], "new")
                self.assertEqual(upload(a, "copy.txt", original)["match"], "binary")
                self.assertEqual(scan.call_count, 1)
                with (patch.object(processor, "split_chunks", side_effect=AssertionError),
                      patch("app.ingestion.versioning.embed_texts", side_effect=AssertionError)):
                    spaced = original.replace("receive ", "receive   ").replace("days of", "days\nof")
                    self.assertEqual(upload(a, "renamed.txt", spaced)["match"], "normalized")
                self.assertEqual(scan.call_count, 2)
                with self.assertRaises(HTTPException) as ambiguous:
                    upload(a, "Other_Policy.txt", changed)
                match = ambiguous.exception.detail["matches"][0]
                self.assertEqual(match["classification"], "potential_conflict")
                self.assertEqual(match["changes"][0]["previous"], original)
                self.assertEqual(match["changes"][0]["incoming"], changed)
                self.assertEqual(client.upsert.call_count, 2)
                revision = upload(a, "HR_v2.txt", changed)
                self.assertEqual(revision["version"], 2)
                self.assertEqual(revision["comparison"]["classification"], "revision")
                self.assertIn("number", revision["comparison"]["changes"][0]["signals"])
                staged = upload(a, "copy.txt", changed.replace("20", " 20"))
                self.assertTrue(staged["staged"])
                self.assertEqual(staged["match"], "normalized")
                self.assertTrue(upload(a, "HR_v2.txt", changed + " Details follow.")["staged"])
                self.assertEqual(client.upsert.call_count, 2)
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
                self.assertEqual(client.upsert.call_count, 6)
                self.assertEqual(db.execute("SELECT count(*) FROM documents").fetchone()["count"], 3)
                self.assertEqual(db.execute("""SELECT count(*) FROM document_versions
                    WHERE staged AND supersedes IS NOT NULL""").fetchone()["count"], 3)
                self.assertEqual(len(list(Path("storage/staged/raw").rglob("*.txt"))), 3)
                from app.ingestion.content_hash import backfill
                db.execute("UPDATE document_versions SET normalized_content_hash=NULL")
                self.assertEqual(backfill(db), (6, 6))
                self.assertEqual(backfill(db), (0, 0))
                self.assertEqual(upload(a, "again.txt", spaced)["match"], "normalized")

                v1, v2, *_ = [r["version_id"] for r in db.execute("""SELECT version_id FROM
                    document_versions JOIN document_catalog USING(document_id)
                    WHERE owner_id=%s AND filename='HR_v1.txt' ORDER BY version_number""", (a,))]
                def search():
                    hits = qdrant_service.search_enterprise_knowledge("annual leave",
                        workspace=sha256(str(a).encode()).hexdigest()[:24], versions=visible_versions(db, a))
                    return [r["content"] for r in hits]

                # Sharing one version must not expose the owner's workspace, drafts or recipient list.
                from app.ingestion.uploads import Sharing, set_sharing, document_inventory, workspace_key
                from app.services.freshness import snapshot
                third = uuid4()
                db.execute("INSERT INTO users(id) VALUES (%s)", (third,))
                doc = db.execute("SELECT document_id FROM document_versions WHERE version_id=%s",
                                 (v1,)).fetchone()["document_id"]
                before, _ = snapshot(db, third)
                with self.assertRaises(HTTPException) as denied:
                    set_sharing(db, a, doc, Sharing(visibility="everyone"))
                self.assertEqual(denied.exception.status_code, 403)
                db.execute("UPDATE users SET role_name='admin' WHERE id=%s", (a,))
                set_sharing(db, a, doc, Sharing(visibility="selected", recipients=[third]))
                after, meta = snapshot(db, third)
                self.assertNotEqual(before, after)
                self.assertEqual(list(meta), [str(v1)])
                self.assertTrue(meta[str(v1)]["shared"])
                self.assertNotIn(str(v1), visible_versions(db, b))
                self.assertEqual(document_inventory(db, third, settings.PROFILE)[0]["recipients"], [])
                hits = qdrant_service.search_enterprise_knowledge("annual leave", workspace=workspace_key(third),
                        versions=visible_versions(db, third), shared_versions=list(meta))
                self.assertEqual({hit["version_id"] for hit in hits}, {str(v1)})
                from datetime import datetime, UTC, timedelta
                future = datetime.now(UTC) + timedelta(days=2)
                with self.assertRaises(HTTPException):
                    set_sharing(db, a, doc, Sharing(visibility="everyone", access_until=future, access_from=future))
                set_sharing(db, a, doc, Sharing(visibility="everyone", access_from=future))
                self.assertNotIn(str(v1), visible_versions(db, b))
                self.assertIn(str(v1), visible_versions(db, a))
                set_sharing(db, a, doc, Sharing(visibility="everyone", access_until=future))
                self.assertIn(str(v1), visible_versions(db, b))
                db.execute("UPDATE document_catalog SET access_until=now() WHERE document_id=%s", (doc,))
                self.assertEqual(snapshot(db, third)[0], before)
                self.assertNotIn(str(v1), visible_versions(db, b))
                self.assertIn(str(v1), visible_versions(db, a))
                from app.services.retrieval.temporal import timeline
                self.assertFalse(timeline(db, third, settings.PROFILE))
                set_sharing(db, a, doc, Sharing(visibility="everyone"))
                self.assertIn(str(v1), visible_versions(db, b))
                set_sharing(db, a, doc, Sharing(visibility="private"))
                self.assertEqual(snapshot(db, third)[0], before)
                self.assertNotIn(str(v1), visible_versions(db, b))
                db.execute("UPDATE users SET role_name='member' WHERE id=%s", (a,))

                # The same PostgreSQL scope drives inventory, cache snapshots and hybrid search.
                hr, eng = uuid4(), uuid4()
                db.execute("INSERT INTO departments(id,name) VALUES (%s,'HR'),(%s,'Engineering')", (hr, eng))
                db.execute("UPDATE users SET role_name='manager' WHERE id=%s", (a,))
                db.execute("INSERT INTO department_members VALUES (%s,%s),(%s,%s),(%s,%s)",
                           (a, hr, third, hr, b, eng))
                with self.assertRaises(HTTPException) as denied:
                    set_sharing(db, a, doc, Sharing(visibility="departments", departments=[eng, hr]))
                self.assertEqual(denied.exception.status_code, 403)
                set_sharing(db, a, doc, Sharing(visibility="departments", departments=[hr]))
                self.assertNotIn(str(v1), visible_versions(db, b))
                self.assertEqual(document_inventory(db, third, settings.PROFILE)[0]["visibility"], "departments")
                stamp, meta = snapshot(db, third)
                self.assertNotEqual(stamp, before)
                hits = qdrant_service.search_enterprise_knowledge("annual leave", workspace=workspace_key(third),
                        versions=visible_versions(db, third), shared_versions=list(meta))
                self.assertEqual({hit["version_id"] for hit in hits}, {str(v1)})
                for uid in (third, a):
                    db.execute("DELETE FROM department_members WHERE user_id=%s", (uid,))
                    self.assertEqual(snapshot(db, third)[0], before)
                    db.execute("INSERT INTO department_members VALUES (%s,%s)", (uid, hr))
                db.execute("UPDATE users SET role_name='admin' WHERE id=%s", (a,))
                set_sharing(db, a, doc, Sharing(visibility="departments", departments=[hr, eng]))
                self.assertIn(str(v1), visible_versions(db, b))
                self.assertIn(str(v1), visible_versions(db, third))
                set_sharing(db, a, doc, Sharing(visibility="private"))
                self.assertFalse(db.execute("SELECT 1 FROM document_departments").fetchone())
                db.execute("UPDATE users SET role_name='member' WHERE id=%s", (a,))

                from app.ingestion.reviews import Submission, Decision, submit, decide, preview, inbox
                from app.services import database
                from contextlib import nullcontext
                db.execute("UPDATE users SET role_name='editor' WHERE id=%s", (a,))
                db.execute("UPDATE users SET role_name='manager' WHERE id IN (%s,%s)", (third, b))
                for reviewer in (a, b):
                    with self.assertRaises(HTTPException):
                        submit(db, a, v2, Submission(reviewer_id=reviewer, current=v1))
                request = Submission(reviewer_id=third, current=v1)
                withdrawn = submit(db, a, v2, request)["id"]
                decide(db, a, withdrawn, Decision(action="withdraw"))
                review = submit(db, a, v2, request)["id"]
                from app.ingestion.version_reports import report, ComparisonRequest
                pair = ComparisonRequest(previous=v1, incoming=v2)
                assigned = ComparisonRequest(previous=v1, incoming=v2, review=review)
                first = report(db, a, pair)
                self.assertFalse(first["cached"])
                self.assertEqual(first["counts"]["modified"], 1)
                with patch("app.ingestion.version_reports.guarded_text", side_effect=AssertionError):
                    self.assertTrue(report(db, a, pair)["cached"])
                for actor, query in [(b, pair), (third, assigned), (a, ComparisonRequest(previous=v2, incoming=v1))]:
                    with self.assertRaises(HTTPException):
                        report(db, actor, query)
                db.execute("UPDATE users SET role_name='manager' WHERE id=%s", (a,))
                set_sharing(db, a, doc, Sharing(visibility="departments", departments=[hr]))
                self.assertTrue(report(db, third, assigned)["cached"])
                with self.assertRaises(HTTPException):
                    report(db, third, pair)
                set_sharing(db, a, doc, Sharing(visibility="private"))
                with self.assertRaises(HTTPException):
                    report(db, third, assigned)
                db.execute("UPDATE users SET role_name='editor' WHERE id=%s", (a,))
                with patch.object(database.pool, "connection", return_value=nullcontext(db)):
                    self.assertEqual(inbox(third)[0]["id"], review)
                    self.assertIn(changed, preview(review, third)["chunks"])
                    with self.assertRaises(HTTPException):
                        preview(review, b)
                with self.assertRaises(HTTPException):
                    publish(db, a, v2, v1)
                approval = Decision(action="approve")
                with self.assertRaises(HTTPException):
                    decide(db, a, review, approval)
                with self.assertRaises(HTTPException):
                    decide(db, third, review, Decision(action="reject"))
                db.execute("DELETE FROM department_members WHERE user_id=%s", (third,))
                with self.assertRaises(HTTPException):
                    decide(db, third, review, approval)
                db.execute("INSERT INTO department_members VALUES (%s,%s)", (third, hr))
                other = db.execute("""SELECT version_id FROM document_versions WHERE document_id=%s
                                    AND version_number=3""", (doc,)).fetchone()["version_id"]
                rejected = submit(db, a, other, request)["id"]
                with patch("app.guardrails.frameworks.issue", return_value=None):
                    decide(db, third, rejected, Decision(action="reject", note="Correct the number."))
                with self.assertRaises(HTTPException):
                    publish(db, a, other, v1)
                self.assertIn(original, search())

                def fail_second(collection, **kwargs):
                    if collection == settings.HYBRID_COLLECTION:
                        raise RuntimeError("second write failed")
                    return memory.upsert(collection, **kwargs)

                with self.assertRaises(HTTPException), db.transaction():
                    publish(db, b, v2, v1)
                with patch.object(client, "upsert", side_effect=fail_second):
                    with self.assertRaisesRegex(RuntimeError, "second write failed"), db.transaction():
                        decide(db, third, review, approval)
                self.assertIn(original, search())
                self.assertNotIn(changed, search())
                with patch.object(client, "retrieve", return_value=[]):
                    with self.assertRaisesRegex(RuntimeError, "Missing version points"), db.transaction():
                        decide(db, third, review, approval)
                self.assertNotIn(changed, search())
                from app.services.freshness import snapshot
                from app.ingestion.uploads import set_authority
                before, _ = snapshot(db, a)
                self.assertEqual(decide(db, third, review, approval), (a, "approved"))
                with self.assertRaises(HTTPException):
                    decide(db, third, review, approval)
                db.execute("UPDATE users SET role_name='member' WHERE id IN (%s,%s,%s)", (a,b,third))
                self.assertEqual(publish(db, a, v2, v1), 2)
                after, meta = snapshot(db, a)
                self.assertNotEqual(before, after)
                self.assertIn(str(v2), meta)
                self.assertNotIn(str(v1), meta)
                with self.assertRaises(HTTPException), db.transaction():
                    set_authority(db, b, v2, "primary")
                set_authority(db, a, v2, "primary")
                self.assertNotEqual(after, snapshot(db, a)[0])
                self.assertIn(changed, search())
                self.assertNotIn(original, search())
                from datetime import date
                from app.ingestion.uploads import set_validity, Validity, document_inventory
                from app.services.retrieval.temporal import plan
                def dates(start, end=None):
                    return Validity(effective_from=start, effective_until=end)
                with self.assertRaises(HTTPException), db.transaction():
                    set_validity(db, b, v2, dates(date(2020,1,1)))
                with self.assertRaises(HTTPException), db.transaction():
                    set_validity(db, a, v2, dates(date(2020,1,1),date(2020,1,1)))
                set_validity(db, a, v1, dates(date(2019,1,1)))
                set_validity(db, a, v2, dates(date(2090,1,1)))
                self.assertIn(original, search())
                self.assertNotIn(changed, search())
                statuses = {r["version_id"]: r["status"] for r in document_inventory(db,a,settings.PROFILE)}
                self.assertEqual((statuses[v1], statuses[v2]), ("active","scheduled"))
                set_validity(db, a, v2, dates(date(2020,1,1),date(2021,1,1)))
                self.assertNotIn(original, search())
                self.assertNotIn(changed, search())
                self.assertIn(str(v2), plan(db,a,"Policy in 2020")[1][0])
                self.assertIn(str(v1), plan(db,a,"Policy in 2019")[1][0])
                set_validity(db, a, v2, dates(date(2020,1,1)))
                with self.assertRaises(HTTPException), db.transaction():
                    publish(db, a, v1, v1)
                self.assertEqual(publish(db, a, v1, v2), 1)
                self.assertIn(original, search())
                self.assertNotIn(changed, search())
                # Correcting an old version's dates can invalidate the restore event.
                set_validity(db, a, v1, dates(date(2019,1,1), date(2020,1,1)))
                statuses = {r["version_id"]: r["status"] for r in document_inventory(db,a,settings.PROFILE)}
                self.assertEqual((statuses[v1], statuses[v2]), ("expired", "active"))
                self.assertIn(changed, search())
                self.assertNotIn(original, search())
                # One publisher, two different department audiences, nearly identical policies.
                db.execute("UPDATE users SET role_name='admin' WHERE id=%s", (a,))
                finance = Sharing(visibility="departments", departments=[hr])
                devops = Sharing(visibility="departments", departments=[eng])
                first = upload(a, "Finance.txt", original, audience=finance)
                set_sharing(db, a, first["document_id"], finance)
                base = db.execute("SELECT version_id FROM document_versions WHERE document_id=%s",
                                  (first["document_id"],)).fetchone()["version_id"]
                with self.assertRaises(HTTPException) as denied:
                    upload(a, "DevOps.txt", changed, str(base), devops)
                self.assertEqual(denied.exception.status_code, 409)
                second = upload(a, "DevOps.txt", changed, audience=devops)
                self.assertEqual(second["action"], "new")
                self.assertNotEqual(second["document_id"], first["document_id"])
                set_sharing(db, a, second["document_id"], devops)
                with self.assertRaises(HTTPException) as review:
                    upload(a, "Finance_v2.txt", changed, audience=finance)
                self.assertEqual([m["target"] for m in review.exception.detail["matches"]], [str(base)])
                self.assertEqual(upload(a, "Finance_v2.txt", changed, str(base), finance)["action"], "revision")
                pending = db.execute("SELECT version_id FROM document_versions WHERE supersedes=%s",
                                     (base,)).fetchone()["version_id"]
                set_sharing(db, a, first["document_id"], Sharing(visibility="departments",departments=[hr,eng]))
                with self.assertRaises(HTTPException) as denied:
                    publish(db, a, pending, base)
                self.assertEqual(denied.exception.status_code, 409)
                set_sharing(db, a, first["document_id"], finance)
                self.assertEqual(publish(db, a, pending, base), 2)
                scan.side_effect = lambda _: "Employee <NAME> receives 10 days."
                self.assertEqual(upload(b, "notes.txt", "Employee Alice receives 10 days.", "separate")["action"], "new")
                self.assertEqual(upload(b, "notes.txt", "Employee Barry receives 10 days.")["action"], "revision")

