"""Regression checks for exported development results. No services required."""
import unittest
from statistics import mean

from evals.development.report import read, section, SIZES


class DevelopmentResults(unittest.TestCase):
    def test_groups(self):
        questions = read("questions")
        self.assertEqual(len(questions), 350)
        self.assertEqual(len(read("candidates")), 5250)
        self.assertEqual(len(read("per_question")), 2520)
        for size in SIZES:
            rows = [r for r in questions if r["size"] == size]
            self.assertEqual(len({r["id"] for r in rows}), 70)
            for r in rows:
                self.assertTrue(0 < int(r["reranked_budget_used"]) <= 1200)
                self.assertEqual(bool(r["reranked_evidence_coverage"]), r["answerable"] == "True")
            for c in read("comparison"):
                if c["size"] != size:
                    continue
                group = c["group"]
                subset = [r for r in rows if r["answerable"] == "True" and
                          (group == "development70" or (r["pilot"] == "True") == (group == "pilot20"))]
                self.assertEqual(len(subset), int(c["answerable"]))
                for key in ("evidence_coverage", "budget_coverage", "recall", "precision", "mrr"):
                    self.assertAlmostEqual(mean(float(r["reranked_"+key]) for r in subset),
                                           float(c[key]), delta=1.1e-6)

    def test_pairs_and_report(self):
        for group, n in (("development70",63), ("new50",45), ("pilot20",18)):
            self.assertIn(f"Question · {n}", section(group))
            for row in read("paired"):
                if row["group"] == group:
                    self.assertEqual(sum(int(row[k]) for k in ("better","equal","worse")), n)
                    self.assertLessEqual(float(row["lower"]),float(row["gain"]))
                    self.assertLessEqual(float(row["gain"]),float(row["upper"]))
