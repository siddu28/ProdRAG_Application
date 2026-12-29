import os
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from app.services import freshness
from app.services.retrieval import conflicts


class ConflictTests(unittest.TestCase):
    def setUp(self):
        self.meta = {v: dict(document=v, authority=None, shared=False) for v in ("a", "b")}
        self.docs = [f"CONTENT: {name}.txt\nEmployees are entitled to take {days} days of annual leave."
                     for name, days in (("HR", 25), ("Benefits", 15))]
        self.query = "How many days of annual leave are employees entitled to?"

    def check(self, historical=False):
        return conflicts.check(None, self.query, self.docs, ["a", "b"], self.meta, Mock(), historical)

    @patch.object(conflicts, "invoke")
    def test_exact_conflict_and_priority(self, call):
        decision, reply, note = self.check()
        self.assertIsNone(note)
        self.assertEqual(decision, "unresolved")
        for text in ["25 days", "15 days", "HR.txt", "Benefits.txt"]:
            self.assertIn(text, reply)
        self.meta["b"]["authority"] = "primary"
        decision, reply, note = self.check()
        self.assertEqual(decision, "preferred")
        self.assertIn("15 days", reply)
        self.assertIn("Benefits.txt", reply)
        self.assertNotIn("25 days", reply)
        self.assertIn("25 days", note)
        self.meta["a"]["shared"] = True
        self.assertEqual(self.check()[0], "unresolved")
        self.meta["a"].update(authority="primary", shared=False)
        self.assertEqual(self.check()[0], "unresolved")
        call.assert_not_called()

    def test_period_change_is_not_conflict(self):
        self.meta["b"]["document"] = "a"
        self.assertIsNone(self.check())
        self.meta["b"]["document"] = "b"
        for i, period in enumerate(["2026-01 to 2026-06", "2026-06 to open"]):
            self.docs[i] = self.docs[i].replace("\n", f"\nPublication window: 2026 | v1 | {period} (exclusive)\n")
        self.assertIsNone(self.check(True))

    @patch.object(conflicts, "invoke", side_effect=["[0]", "[]", "[9]", TimeoutError()])
    def test_review_only_accepts_indices(self, call):
        self.docs[1] = "CONTENT: Benefits.txt\nAnnual leave entitlement is 15 days for employees."
        self.assertEqual(self.check()[0], "unresolved")
        self.assertIsNone(self.check())
        self.assertEqual(self.check()[0], "unverified")
        self.assertEqual(self.check()[0], "unverified")

    def test_unrelated_or_agreeing(self):
        self.docs[1] = self.docs[1].replace("15", "25")
        self.assertIsNone(self.check())
        self.query = "How to debug Kubernetes pods?"
        self.assertIsNone(self.check())

    def test_legacy_and_explicit_recall(self):
        personal = [dict(kind="name", body="Sam"), dict(kind="episode", body="I fixed Redis")]
        legacy = dict(kind="episode", body="Question: Leave?\nAnswer: 15 days")
        items = personal + [legacy, dict(legacy, source_snapshot="old")]
        self.assertEqual(freshness.current_items(items, "new"), personal)
        self.assertEqual(len(freshness.current_items(items, "old")), 3)
        self.assertIn("Historical answer", freshness.historical_items(items, "new")[-1]["body"])
        self.assertFalse(legacy["body"].startswith("Historical"))

    @unittest.skipUnless(os.getenv("TEST_CATALOG_DB") == "1", "Requires local PostgreSQL")
    def test_transcript_preserved_but_summary_and_answer_filtered(self):
        import psycopg
        from app.services import database, chat_memory
        with psycopg.connect(**database.pool.kwargs) as db, db.transaction(force_rollback=True):
            schema = "history_" + uuid4().hex
            db.execute(f"CREATE SCHEMA {schema}")
            db.execute(f"SET LOCAL search_path TO {schema}")
            db.execute("CREATE TABLE conversation_summaries(conversation_id int, through_id int, summary text, source_snapshot text)")
            db.execute("INSERT INTO conversation_summaries VALUES(1,2,'15 days summary','old')")
            db.execute("CREATE TABLE messages(id int, conversation_id int, role text, content text, metadata jsonb)")
            db.execute("""INSERT INTO messages VALUES
                (1,1,'user','annual leave?','{}'),
                (2,1,'assistant','15 days','{"sources":["old"],"source_snapshot":"old"}'),
                (3,1,'assistant','25 days','{"sources":["new"],"source_snapshot":"new"}'),
                (4,1,'assistant','conflicting data','{"status":"Source conflict"}')""")
            history = chat_memory.rolling_history(db, 1, "new")
            self.assertIn("annual leave?", history)
            self.assertIn("25 days", history)
            self.assertNotIn("15 days", history)
            self.assertNotIn("conflicting data", history)
            self.assertEqual(db.execute("SELECT content FROM messages WHERE id=2").fetchone()["content"], "15 days")
