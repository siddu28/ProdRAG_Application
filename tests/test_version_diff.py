import unittest
from unittest.mock import patch

from app.ingestion import version_diff as diff


class VersionDiffTests(unittest.TestCase):
    def test_fact_templates(self):
        for original, changed in [("30 days", "30 hours"), ("July 1", "May 1"),
                                  ("must", "may"), ("employees", "contractors"),
                                  ("Monday", "Friday"), ("$25", "$50"), ("15%", "18%")]:
            self.assertTrue(diff.direct_change("Policy " + original, "Policy " + changed))

    def test_exact_reorder_and_repeated_text(self):
        with patch.object(diff, "embed_texts", side_effect=AssertionError):
            result = diff.compare_text("One. Two. One.", "Two. One.")
        self.assertEqual(result["counts"], dict(added=0, removed=1, unchanged=2, modified=0))

    def test_all_kinds(self):
        old = "Leave lasts 25 days. Insurance is included. Keep a receipt."
        new = "Keep a receipt. Leave lasts 30 days. Bonuses begin in May."
        with patch.object(diff, "embed_texts", return_value=[[1,0],[0,1],[1,0],[0,-1]]), \
                patch.object(diff, "judge", side_effect=AssertionError):
            result = diff.compare_text(old, new)
        self.assertEqual(set(result["counts"].values()), {1})
        self.assertEqual(result["items"][0]["reason"], "Numbers changed from 25 to 30")

    def test_judge_and_fallback(self):
        for labels, kind, uncertain in [(["same"], "unchanged", 0), (["changed"], "modified", 0),
                                        ([], "modified", 1), (["unrelated"], "removed", 0)]:
            with patch.object(diff, "embed_texts", return_value=[[1,0],[1,0]]), \
                    patch.object(diff, "judge", return_value=labels):
                result = diff.compare_text("Send written notice.", "Submit written notice.")
            self.assertEqual(result["items"][0]["kind"], kind)
            self.assertEqual(result["uncertain"], uncertain)

    def test_judge_batch_limit(self):
        import numpy as np
        old = "\n".join(f"Office {i} opens early." for i in range(10))
        new = old.replace("opens early", "starts early")
        with patch.object(diff, "embed_texts", return_value=np.vstack([np.eye(10)]*2)), \
                patch.object(diff, "judge", return_value=["same"]*8) as judge:
            result = diff.compare_text(old, new)
        self.assertEqual(len(judge.call_args.args[0]), 8)
        self.assertEqual(result["uncertain"], 2)

    def test_invalid_model_output(self):
        with patch("app.gateway.get_langchain_llm"), patch.object(diff, "invoke", return_value='["invented"]'):
            self.assertEqual(diff.judge([["a", "b"]]), [])
