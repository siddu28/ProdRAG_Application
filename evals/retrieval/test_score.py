"""Offline regression checks for Phase 6."""
from collections import defaultdict
import csv
import json
from statistics import mean
import unittest

from evals.retrieval.report import OUT, read


class RetrievalTest(unittest.TestCase):
    def test_run(self):
        runs = json.loads((OUT/"run.json").read_bytes())["runs"]
        self.assertEqual(len(runs),12)
        for run in runs.values():
            self.assertTrue(run["collection"].startswith("eval_"))
            self.assertEqual(len(run["queries"]),70)
            self.assertEqual(len({r["id"] for r in run["queries"]}),70)
            for r in run["queries"]:
                self.assertEqual(len(set(r["vector_ids"])),run["depth"])
                self.assertEqual(sorted(r["vector_ids"]),sorted(r["reranked_ids"]))
        controls = read("controls")
        self.assertEqual(len(controls),210)
        self.assertTrue(all(r["vector_match"]==r["reranked_match"]=="True" for r in controls))

    def test_grid(self):
        fields = ("label","depth","stage","k")
        def key(r):
            return tuple(r[f] for f in fields)
        scores = read("questions")
        self.assertEqual(len(scores),70*96*4)
        cases = defaultdict(list)
        series = defaultdict(dict)
        for r in scores:
            cases[key(r),r["budget"]].append(r)
            self.assertLessEqual(int(r["chunks"]),int(r["k"]))
            self.assertLessEqual(int(r["tokens"]),int(r["budget"]) or 10**6)
            self.assertEqual(bool(r["coverage"]),r["answerable"]=="True")
            if r["coverage"]:
                series[key(r),r["id"]][r["budget"]]=float(r["coverage"])
        for values in series.values():
            seq = [values[b] for b in ("1200","1800","2400","0")]
            self.assertEqual(seq,sorted(seq))
        self.assertEqual(len(cases),384)
        ranking = {(r["group"],key(r)):r for r in read("ranking")}
        self.assertEqual(len(ranking),288)
        results = read("comparison")
        self.assertEqual(len(results),1152)
        for r in results:
            group = r["group"]
            rows = [q for q in cases[key(r),r["budget"]] if q["coverage"] and
                    (group=="development70" or (q["pilot"]=="True")== (group=="pilot20"))]
            self.assertEqual(len(rows),int(r["n"]))
            self.assertEqual(len(rows),sum(int(r[k]) for k in ("better","equal","worse")))
            self.assertAlmostEqual(mean(float(q["coverage"]) for q in rows),float(r["coverage"]),delta=1.1e-6)
            if r["budget"]=="0":
                self.assertEqual(r["coverage"],ranking[group,key(r)]["evidence_coverage"])

    def test_previous_scores(self):
        with (OUT.parents[1]/"overlap/results/comparison.csv").open(encoding="utf8",newline="") as f:
            old = {(r["group"],r["size"]):r for r in csv.DictReader(f)}
        for r in read("ranking"):
            if r["depth"]=="15" and r["stage"]=="reranked" and r["k"]=="5":
                prev = old[r["group"],r["label"]]
                for k in ("recall","precision","mrr","hit","ndcg","evidence_coverage"):
                    self.assertEqual(r[k],prev[k])
