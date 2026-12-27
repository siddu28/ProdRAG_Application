import os
import unittest
from unittest.mock import patch

with patch.dict(os.environ, LOCAL_RAG="true"):
    from app.services import history_search as history
    from app.agents.intent import classify


class HistoryTests(unittest.TestCase):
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
