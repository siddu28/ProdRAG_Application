"""Independently check saved Phase 3 metrics and print paired recall changes."""
import csv
import json
from math import log2
from pathlib import Path
from statistics import mean

OUT = Path(__file__).parent / "results"


def main():
    rows = json.loads((OUT/"comparison_rankings.json").read_bytes())
    results = json.loads((OUT/"comparison.json").read_bytes())["results"]
    with (OUT/"comparison.csv").open(encoding="utf8") as handle:
        details = list(csv.DictReader(handle))
    assert len(details) == 70*5*3 and len({r["id"] for r in rows}) == len(rows) == 70
    assert sum(bool(r["relevant_ids"]) for r in rows) == 63
    assert all(bool(d["recall"]) == (d["answerable"] == "True") for d in details)
    for r in rows:
        for a,b in [("A","E"),("C","D")]:
            assert sorted(r[a]["ids"]) == sorted(r[b]["ids"])
    for method in "ABCDE":
        print(method,results[method]["timing_ms"])
        for k in (5,10,30):
            values = []
            for r in rows:
                truth = set(r["relevant_ids"])
                if not truth:
                    continue
                ranks = [n for n,i in enumerate(r[method]["ids"][:k],1) if i in truth]
                gain = sum(1/log2(n+1) for n in ranks)
                ideal = sum(1/log2(n+1) for n in range(1,min(len(truth),k)+1))
                values.append((len(ranks)/len(truth), len(ranks)/k,
                               1/min(ranks) if ranks else 0, gain/ideal))
            scores = results[method][str(k)]
            for field, obs in zip(("recall","precision","mrr","ndcg"),zip(*values)):
                assert abs(scores[field]-mean(obs)) < 1e-6
            print(k, *(scores[f] for f in ("recall","precision","mrr","ndcg","evidence_coverage","misses")))
    for a,b,k in [("A","C",30),("E","D",10),("E","D",5)]:
        changes = {}
        for r in rows:
            truth = set(r["relevant_ids"])
            delta = len(truth.intersection(r[b]["ids"][:k])) - len(truth.intersection(r[a]["ids"][:k]))
            if delta:
                changes[r["id"]] = delta
        print(a,b,k,changes)
    for r in rows:
        if r["id"] in (4,31,46):
            print(r["id"], {s:[j for j,i in enumerate(r[s]["ids"],1) if i in r["relevant_ids"]] for s in "ABCDE"})


if __name__ == "__main__":
    main()
