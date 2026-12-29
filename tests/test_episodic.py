import json
import os
import unittest
from unittest.mock import patch

with patch.dict(os.environ, LOCAL_RAG="true", GROQ_API_KEY="test"):
    from app.agents.intent import classify
    from app.services import episodic as ep


class EpisodeTests(unittest.TestCase):
    def setUp(self):
        self.turns = [
            {"role": "user", "content": "My Kubernetes pod is crashing."},
            {"role": "assistant", "content": "Increase the limit to 512Mi."},
            {"role": "user", "content": "Yes, that worked!"}]
        self.data = dict(status="resolved", topic="Kubernetes pod",
                         action="Increase the limit to 512Mi", outcome="Yes, that worked!")

    def test_confirmation(self):
        result = ep.parse(json.dumps(self.data), self.turns)
        self.assertIn("512Mi", result.display())
        self.assertIsNone(ep.parse("{}", self.turns))

    def test_unconfirmed(self):
        for changes in [dict(action="Increase to 1Gi"), dict(topic="DNS outage"),
                        dict(status="failed"), dict(outcome="It worked.")]:
            self.assertIsNone(ep.parse(json.dumps(self.data | changes), self.turns))
        self.assertIsNone(ep.parse(json.dumps(self.data), self.turns[-1:]))

    def test_negative(self):
        self.turns[-1]["content"] = "No, that didn't work."
        self.data["outcome"] = self.turns[-1]["content"]
        self.assertIsNone(ep.parse(json.dumps(self.data), self.turns))
        self.data["status"] = "failed"
        self.assertIsNotNone(ep.parse(json.dumps(self.data), self.turns))

    def test_duplicate(self):
        item = ep.Episode(**self.data)
        self.assertTrue(ep.duplicate(item, [self.data]))
        self.assertFalse(ep.duplicate(item, [self.data | dict(status="failed")]))
        self.assertFalse(ep.duplicate(item, [self.data | dict(action="Increase the limit to 256Mi")]))

    def test_routing(self):
        self.assertEqual(classify("What is Kubernetes HPA?"), "direct")
        self.assertEqual(classify("That worked!"), "memory")
        self.assertEqual(classify("How is it different from VPA?"), "follow_up")
        for query in ["How did we fix the Redis timeout?", "Do you remember how we fixed the Redis timeout?"]:
            self.assertEqual(classify(query), "memory")
            result = ep.recall([{"kind": "episode", "body": "Redis timeout: restart worker"}], "u", query)
            self.assertIn("restart worker", result)

    @patch.object(ep, "invoke")
    @patch.object(ep, "context", return_value=None)
    def test_no_context_no_model(self, context, invoke):
        ep.review("u", "t", 1)
        invoke.assert_not_called()

    @patch.object(ep.frameworks, "safe_contexts", return_value=True)
    @patch.object(ep.freshness, "snapshot", return_value=("new", {}))
    @patch.object(ep, "enabled", return_value=True)
    @patch.object(ep.database, "pool")
    def test_confirmation_inherits_only_current_evidence(self, pool, enabled, snapshot, safe):
        db = pool.connection.return_value.__enter__.return_value
        assistant = dict(id=1, role="assistant", content="Restart the Redis worker.", status="Answered",
                         documented=True, snapshot="old")
        db.execute.return_value.fetchall.return_value = [
            dict(id=2, role="user", content="That worked!", status=None), assistant]
        with patch.object(ep.settings, "TOKEN_INDEX", True):
            self.assertIsNone(ep.context("u", "t", 2))
            assistant["snapshot"] = "new"
            turns, source = ep.context("u", "t", 2)
            self.assertEqual(source, "new")
            self.assertEqual(len(turns), 2)

    def test_reject_unconfirmed_action_from_earlier_question(self):
        self.turns[0]["content"] += " Increase the limit to 512Mi?"
        self.turns[1]["content"] = "I have no evidence for that."
        self.assertIsNone(ep.parse(json.dumps(self.data), self.turns))

    def test_decision_needs_user_evidence(self):
        self.turns[-1]["content"] = "We decided to use PostgreSQL for billing."
        self.data.update(status="decision", topic="billing", outcome=self.turns[-1]["content"])
        self.assertIsNone(ep.parse(json.dumps(self.data), self.turns))
        self.data["action"] = "use PostgreSQL"
        self.assertIsNotNone(ep.parse(json.dumps(self.data), self.turns))

    @patch.object(ep, "enabled", return_value=False)
    @patch.object(ep.database, "pool")
    @patch.object(ep, "invoke")
    def test_disabled(self, invoke, pool, enabled):
        ep.review("u", "t", 1)
        invoke.assert_not_called()
