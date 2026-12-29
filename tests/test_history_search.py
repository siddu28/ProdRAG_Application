import os
import unittest
from unittest.mock import Mock, patch

with patch.dict(os.environ, LOCAL_RAG="true"):
    from app.services import history_search as history
    from app.agents.intent import classify


class HistoryTests(unittest.TestCase):
    def test_previous_question_routing(self):
        self.assertEqual(classify("Your previous question in this chat was:"), "memory")
        self.assertEqual(history.parse("My last question was?"), history.Request("", "previous_question"))
        self.assertIsNone(history.parse("Your previous question in this chat was: How do I fix a pod?"))
        for q in ("what's the previous question i asked?", "What’s my last question?",
                  "what is the preivous questuion I asked", "What did I just ask you?",
                  "Repeat my last question in this chat", "what did I ask last?"):
            self.assertEqual(classify(q), "memory", q)
            self.assertEqual(history.parse(q), history.Request("", "previous_question"), q)
        for q in ("What was the previous annual leave policy?", "Explain the previous question in detail"):
            self.assertIsNone(history.parse(q))

    @patch.object(history, "rank", side_effect=AssertionError("No semantic ranking needed"))
    def test_previous_question_is_local_and_skips_retries(self, rank):
        db = Mock()
        request = history.parse("What's the previous question I asked?")
        db.execute.return_value.fetchone.side_effect = [
            dict(id=6, content="Your previous question in this chat was:"),
            dict(id=4, content="What was my last question?"),
            dict(id=2, content="How many days of leave?"), None]
        self.assertIn("How many days of leave?", history.recall(db, "user", "chat", request))
        self.assertEqual(db.execute.call_args.args[1], ("user", "chat", 4, 4))
        self.assertIn("couldn't find", history.recall(db, "user", "new", request))
        rank.assert_not_called()

    def test_previous_discussion(self):
        for q in ("have we previously discussed regarding the fixing pod issue?",
                  "have discussed previously related to fixing the pod running issue?",
                  "Have previously talked about pods?",
                  "Were pod issues discussed earlier?",
                  "Discussed pods before?",
                  "do we discussed about the pods previously?",
                  "Did I ask you about pods earlier?", "Show my past questions about pods"):
            self.assertEqual(classify(q), "memory")
            self.assertEqual(history.parse(q).scope, "all")
            self.assertIn("pod", history.parse(q).topic)

    def test_scope(self):
        self.assertEqual(history.parse("have discussed previously related to fixing the pod running issue?"),
                         history.Request("fixing the pod running issue", "all"))
        self.assertEqual(history.parse("What did we discuss last time?").scope, "last")
        self.assertEqual(history.parse("Did we discuss pods in another chat?"), history.Request("pods", "other"))
        self.assertEqual(history.parse("What did we discuss in this chat?"), history.Request("", "current"))

    def test_technical_question_still_searches_documents(self):
        for q in ("How to fix if pods are not running?", "How did we fix pods previously?",
                  "How do I fix the pod issue we discussed earlier?",
                  "Have pods stopped running?",
                  "Did we discuss pods? How do I debug them?"):
            self.assertIsNone(history.parse(q))

    @patch.object(history, "embed_query", side_effect=RuntimeError)
    def test_stem_fallback_excludes_unrelated_fixes(self, _):
        rows = [dict(id=1, matches=["fix"]), dict(id=2, matches=["fix", "pod"])]
        self.assertEqual(history.rank("fixing pod issue", rows), [rows[1]])

    @patch.object(history, "embed_query", return_value=[1., 0.])
    @patch.object(history, "embed_texts", return_value=[[1., 0.], [0., 1.]])
    def test_semantic_match_without_shared_terms(self, *_):
        rows = [dict(id=1, question="Pod startup failures", matches=[]),
                dict(id=2, question="Redis timeout", matches=[])]
        self.assertEqual(history.rank("Containers won't start", rows), [rows[0]])
