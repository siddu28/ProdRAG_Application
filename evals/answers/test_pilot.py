"""Offline checks for the frozen answer pilot and RAGAS retrieval scores."""
import csv
import json
from statistics import mean
import unittest
from evals.answers.generate import OUT,load,signature


class PilotTest(unittest.TestCase):
    def test_prompts(self):
        data = json.loads((OUT/"inputs.json").read_bytes())
        self.assertEqual(len(data),210)
        self.assertEqual(len({(r["id"],r["label"]) for r in data}),210)
        for s in data:
            self.assertLessEqual(s["bge_tokens"],2400)
            self.assertTrue(all(c in s["messages"][1]["content"] for c in s["contexts"]))
        keys = {signature(s) for s in data}
        pilot = [r for r in load("answers.jsonl") if r["id"] in (29,100)]
        self.assertEqual(len(pilot),6)
        for a in pilot:
            self.assertIn(a["input_hash"],keys)
            self.assertTrue(a["answer"] and a["input_tokens"]>0 and a["output_tokens"]>0)
        scores = {(r["key"],r["metric"]):r["value"] for r in load("scores.jsonl")}
        review = {r["key"]:r["abstained"] for r in load("reviews.jsonl")}
        for a in pilot:
            self.assertEqual(review[a["key"]],a["id"]==100)
            if a["id"]==29:
                for metric in ("faithfulness","correctness","relevancy","context_recall"):
                    self.assertTrue(0<=scores[a["key"],metric]<=1)

    def test_contexts(self):
        with (OUT/"context.csv").open() as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows),189)
        with (OUT.parents[1]/"fine_overlap/results/comparison.csv").open() as f:
            old = {r["label"]:float(r["coverage"]) for r in csv.DictReader(f) if r["group"]=="development70"}
        for k in ("448/0","448/16","256/32"):
            subset = [r for r in rows if r["label"]==k]
            self.assertEqual(len({r["id"] for r in subset}),63)
            self.assertAlmostEqual(mean(float(r["coverage"]) for r in subset),old[k],delta=1.1e-6)
