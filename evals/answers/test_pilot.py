"""Offline checks for the frozen answer pilot and RAGAS retrieval scores."""
import csv
import json
from statistics import mean
import unittest
from evals.answers.generate import OUT,load,signature
from evals.answers.report import CORE, differences, summarize
from evals.answers.reduced import LABELS, IDS, sample, select, active_answers


class PilotTest(unittest.TestCase):
    def test_completed_reduced_evaluation(self):
        with (OUT/"reduced/answers.csv").open(encoding="utf8") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows),40)
        scored = [r for r in rows if r["answerable"]=="True"]
        self.assertEqual(len(scored),36)
        for r in scored:
            for metric in CORE:
                # The cosine similarity used by relevancy can round just above 1.
                upper = 1+1e-12 if metric=="relevancy" else 1
                self.assertTrue(0<=float(r[metric])<=upper,(r["id"],r["label"],metric))
        for r in rows:
            if r["answerable"]=="False":
                self.assertIn(r["abstained"],("True","False"))
                self.assertTrue(all(r[k]=="" for k in CORE))
        with (OUT/"reduced/metrics.csv").open(encoding="utf8") as f:
            metrics = list(csv.DictReader(f))
        self.assertEqual({r["metric"] for r in metrics},set(CORE))
        for r in metrics:
            self.assertEqual(int(r["n"]),18)
            for label in LABELS:
                values = [float(a[r["metric"]]) for a in scored if a["label"]==label]
                self.assertAlmostEqual(float(r[label]),mean(values),delta=1e-6)

    def test_reduced(self):
        chosen = sample()
        self.assertEqual(len(chosen),20)
        self.assertEqual(len({q["domain"] for q in chosen}),11)
        inputs = select(json.loads((OUT/"inputs.json").read_bytes()))
        expected = {(i,k) for i in IDS for k in LABELS}
        self.assertEqual({(s["id"],s["label"]) for s in inputs},expected)
        self.assertEqual(sum(s["answerable"] for s in inputs),36)
        answers = active_answers({signature(s):s for s in inputs},load("answers.jsonl"))
        pairs = {(a["id"],a["label"]) for a in answers}
        self.assertTrue(pairs<=expected)
        self.assertEqual(len(pairs),len(answers))
        self.assertEqual(active_answers({},answers),[])
        with (OUT/"reduced/answers.csv").open(encoding="utf8") as f:
            self.assertEqual({(int(r["id"]),r["label"]) for r in csv.DictReader(f)},pairs)

    def test_partial_batches(self):
        # Zero is a real score. Exclude a question from all means if one score is missing.
        labels = ["448/16","448/0","256/32"]
        rows = [dict(id=i,label=k,answerable=True,input_tokens=50,output_tokens=10,
                     generation_ms=100,**{name:i for name in CORE}) for k in labels for i in (0,1)]
        rows[-1]["faithfulness"] = ""
        for r in summarize(rows,labels):
            self.assertEqual(r["scored_questions"],1)
            self.assertEqual(r["correctness"],0)
            self.assertEqual(r["generated_questions"],2)
        for r in summarize(rows[:-2],labels):
            self.assertEqual(r["generated_questions"],0)
            self.assertEqual(r["faithfulness"],"")

    def test_paired_differences(self):
        rows = [dict(id=i,label=k,answerable=True,**{name:float(k==LABELS[0]) for name in CORE})
                for k in LABELS for i in (1,2)]
        rows[-1]["correctness"] = ""
        records = {r["metric"]:r for r in differences(rows,LABELS)}
        self.assertEqual(records["correctness"]["n"],1)
        self.assertEqual(records["faithfulness"]["n"],2)
        for r in records.values():
            self.assertEqual(r["left_wins"],r["n"])
            self.assertEqual((r["lower"],r["difference"],r["upper"]),(1,1,1))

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
