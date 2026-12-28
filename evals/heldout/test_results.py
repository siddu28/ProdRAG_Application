"""Offline validation of Phase 8 test isolation, retrieval and checkpoint integrity."""
import csv
import json
from statistics import mean
import unittest

from evals.heldout.generate import OUT,load,signature,frozen
from evals.heldout.report import records,CORE


class HeldoutTest(unittest.TestCase):
    def test_isolation(self):
        cfg,rows = frozen()
        golden = OUT.parents[1]/"golden"
        dev = {s["id"] for s in map(json.loads,(golden/"development.jsonl").read_bytes().splitlines())}
        test = {s["id"]:s for s in map(json.loads,(golden/"test.jsonl").read_bytes().splitlines())}
        self.assertFalse(dev.intersection(test))
        self.assertEqual(set(test),{r["id"] for r in rows})
        self.assertEqual(len(test),30)
        for row in rows:
            ref = test[row["id"]]
            self.assertEqual(ref["split"],"test")
            self.assertEqual(row["reference"],ref["reference"])
            self.assertEqual(row["question"],ref["question"])
            self.assertLessEqual(row["bge_tokens"],cfg["context_budget_bge_tokens"])
            self.assertTrue(0<len(row["contexts"])<=cfg["final_k"])
            self.assertTrue(all(c in row["messages"][1]["content"] for c in row["contexts"]))

    def test_context(self):
        cfg,rows = frozen()
        q = json.loads((OUT/"run.json").read_bytes())["queries"]
        self.assertEqual(len(q),30)
        for r in q:
            self.assertEqual(len(set(r["vector_ids"])),cfg["candidate_count"])
            self.assertEqual(sorted(r["vector_ids"]),sorted(r["reranked_ids"]))
        data = records()
        self.assertEqual({x["id"] for x in data},{x["id"] for x in q})
        self.assertEqual(sum(r["answerable"] for r in data),27)
        with (OUT/"context.csv").open(encoding="utf8") as f:
            for r in csv.DictReader(f):
                if r["answerable"]=="False":
                    self.assertFalse(r["coverage"])
                    continue
                self.assertAlmostEqual(float(r["precision"]),int(r["hits"])/int(r["chunks"]),delta=1e-6)
                self.assertAlmostEqual(float(r["recall"]),int(r["hits"])/int(r["relevant"]),delta=1e-6)
                self.assertLessEqual(float(r["coverage"]),float(r["top10_coverage"]))
                self.assertLessEqual(float(r["top10_coverage"]),float(r["vector_coverage"]))

    def test_generation(self):
        cfg,rows = frozen()
        inputs = {r["id"]:r for r in rows}
        answers = load("answers.jsonl",OUT)
        self.assertEqual(len(answers),30)
        self.assertEqual(set(inputs),{a["id"] for a in answers})
        for a in answers:
            self.assertEqual(a["input_hash"],signature(inputs[a["id"]]))
            self.assertEqual(a["model"],cfg["model"])
            self.assertTrue(a["answer"].strip())
            self.assertGreater(a["input_tokens"],0)
            self.assertGreater(a["output_tokens"],0)

    def test_report(self):
        rows = records()
        metrics = load("scores.jsonl",OUT)
        self.assertEqual(len(metrics),108)
        self.assertEqual(len(metrics),len({(m["metric"],m["key"]) for m in metrics}))
        self.assertEqual(len(metrics),sum(r[k]!="" for r in rows for k in CORE))
        for r in rows:
            if not r["answerable"]:
                self.assertIn(r["abstained"],(True,False))
                self.assertTrue(all(r[k]=="" for k in CORE))
            else:
                for k in CORE:
                    upper = 1+1e-12 if k=="relevancy" else 1
                    self.assertTrue(0<=r[k]<=upper,(r["id"],k))
        with (OUT/"metrics.csv").open(encoding="utf8") as f:
            for r in csv.DictReader(f):
                values = [item[r["metric"]] for item in rows if item[r["metric"]]!=""]
                self.assertEqual(len(values),int(r["n"]))
                if values:
                    self.assertAlmostEqual(mean(values),float(r["mean"]))
        self.assertEqual((OUT/"report.html").read_text(encoding="utf8").count("<details>"),30)
