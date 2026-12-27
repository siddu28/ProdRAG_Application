"""Checks for the saved overlap experiment, including parity with Phase 4."""
import csv
import json
from statistics import mean
import unittest

from evals.overlap.score import SIZES, OUT, PRIOR, repeated_fraction
from evals.overlap.report import read


class TestOverlap(unittest.TestCase):
    def test_duplicate_positions(self):
        def c(d,a,b):
            return dict(document=d,start=a,end=b)
        self.assertEqual(repeated_fraction([c("a",0,10),c("b",0,10)]),0)
        self.assertEqual(repeated_fraction([c("a",5,15),c("a",0,10),c("a",6,9)]),8/23)

    def test_retrievals(self):
        state = json.loads((OUT/"run.json").read_bytes())
        self.assertEqual(set(state["runs"]),set(SIZES))
        for name,run in state["runs"].items():
            self.assertEqual(len({q["id"] for q in run["queries"]}),70)
            self.assertTrue(run["collection"].startswith("eval_"))
            self.assertLessEqual(run["mean_overlap"], int(name.split("/")[1]))
            self.assertEqual(run["over_512"],0)
            self.assertEqual(run["duplicates"],0)
            for q in run["queries"]:
                self.assertEqual(len(set(q["vector_ids"])),15)
                self.assertEqual(sorted(q["reranked_ids"]),sorted(q["vector_ids"]))
        self.assertEqual(len(read("candidates")),9450)
        self.assertEqual(len(read("per_question")),4536)

    def test_scores(self):
        with (PRIOR/"comparison.csv").open(encoding="utf8",newline="") as f:
            old = {(r["group"], r["size"]):r for r in csv.DictReader(f)}
        rows = read("questions")
        self.assertEqual(len(rows),630)
        for r in rows:
            self.assertEqual(bool(r["reranked_evidence_coverage"]),r["answerable"]=="True")
            self.assertTrue(0<int(r["reranked_budget_used"])<=1200)
            self.assertTrue(0<=float(r["repeated_fraction"])<1)
            if r["size"].endswith("/0"):
                self.assertEqual(float(r["repeated_fraction"]),0)
        summary = read("comparison")
        self.assertEqual(len(summary),27)
        for r in summary:
            if r["origin"]=="phase4":
                control = old[r["group"], r["chunk_tokens"]]
                for field in control.keys()-{"size"}:
                    self.assertEqual(r[field],control[field],field)
            answers = [q for q in rows if q["size"]==r["size"] and q["answerable"]=="True"
                       and (r["group"]=="development70" or (r["group"]=="pilot20")== (q["pilot"]=="True"))]
            self.assertEqual(len(answers),int(r["answerable"]))
            for metric in ("evidence_coverage","budget_coverage","precision","recall","mrr"):
                self.assertAlmostEqual(float(r[metric]), mean(float(q["reranked_"+metric]) for q in answers),
                                       delta=1.1e-6)

    def test_pairs(self):
        sizes = {"development70":63,"new50":45,"pilot20":18}
        for r in read("paired"):
            self.assertEqual(sum(int(r[k]) for k in ("better","equal","worse")),sizes[r["group"]])
            self.assertLessEqual(float(r["lower"]),float(r["gain"]))
            self.assertLessEqual(float(r["gain"]),float(r["upper"]))
