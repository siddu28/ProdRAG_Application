"""Regression checks against the shipped raw rankings and reference metrics."""
import csv
import json
from statistics import mean
import unittest

from evals.fine_overlap.report import OUT, read, section


class FineOverlapTest(unittest.TestCase):
    def test_rankings(self):
        for name,n in (("run",70),("boundary",12)):
            runs = json.loads((OUT/(name+".json")).read_bytes())["runs"]
            self.assertEqual(len(runs),6)
            for label,run in runs.items():
                self.assertTrue(run["collection"].startswith("eval_"))
                self.assertEqual(len(run["queries"]),n)
                self.assertEqual(len({r["id"] for r in run["queries"]}),n)
                self.assertLessEqual(run["mean_overlap"],int(label.split("/")[1]))
                for r in run["queries"]:
                    self.assertEqual(len(set(r["vector_ids"])),30)
                    self.assertEqual(sorted(r["vector_ids"]),sorted(r["reranked_ids"]))

    def test_controls(self):
        with (OUT.parents[1]/"retrieval/results/comparison.csv").open(encoding="utf8",newline="") as f:
            controls = {(r["group"],r["label"]):r for r in csv.DictReader(f)
                        if r["depth"]=="30" and r["k"]=="10" and r["stage"]=="reranked" and r["budget"]=="2400"}
        for r in read("comparison"):
            if r["origin"]=="phase6":
                group = "new50" if r["group"]=="beyond_pilot50" else r["group"]
                control = controls[group,r["label"]]
                for k in ("coverage","full","tokens","chunks","p50","p95"):
                    self.assertEqual(r[k],control[k])

    def test_groups(self):
        questions = read("questions")
        self.assertEqual(len(questions),492)
        for r in questions:
            self.assertTrue(0<int(r["tokens"])<=2400 and 0<int(r["chunks"])<=10)
            self.assertEqual(bool(r["coverage"]),r["answerable"]=="True")
            if r["coverage"]:
                self.assertLessEqual(float(r["coverage"]),float(r["top10_coverage"]))
                self.assertLessEqual(float(r["top10_coverage"]),float(r["vector_coverage"]))
            if r["label"]==r["anchor"]:
                self.assertEqual(r["single_chunk"],"False")
        comparison = read("comparison")
        self.assertEqual(len(comparison),30)
        for r in comparison:
            g = r["group"]
            items = [q for q in questions if q["label"]==r["label"] and q["coverage"] and
                     ((g=="development70" and q["source"]=="run") or
                      (g=="beyond_pilot50" and q["pilot"]=="False") or
                      (g=="boundary12" and q["source"]=="boundary") or
                      (g.startswith("break_") and g[6:]==q["anchor"]))]
            self.assertEqual(len(items),int(r["n"]))
            self.assertAlmostEqual(mean(float(q["coverage"]) for q in items),float(r["coverage"]),delta=1.1e-6)
        for i,g in enumerate(sorted({r["group"] for r in comparison})):
            self.assertIn("Coverage by question",section(g,i))
