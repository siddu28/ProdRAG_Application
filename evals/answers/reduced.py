"""Fixed development sample for the two-setting Phase 7 comparison."""
from collections import Counter
from pathlib import Path
import json

HERE = Path(__file__).resolve().parent
LABELS = ("448/16","256/32")
IDS = (98,100,1,2,3,4,10,11,13,19,22,25,28,29,39,48,57,63,75,84)
COUNTS = dict(factual=4,explanation=3,troubleshooting=3,comparison=2,multi_hop=2,
              paraphrase=2,boundary=2,unanswerable=2)


def sample():
    dev = HERE.parent/"golden"/"development.jsonl"
    records = {s["id"]:s for s in map(json.loads,dev.read_bytes().splitlines())}
    selected = [records[i] for i in IDS]
    assert len(set(IDS))==len(selected)==20
    assert all(s["split"]=="development" for s in selected)
    assert Counter(s["category"] for s in selected)==COUNTS
    assert len({s["domain"] for s in selected})==11
    assert sum(s["answerable"] for s in selected)==18
    return selected


def select(rows):
    by_key = {(r["id"],r["label"]):r for r in rows}
    chosen = [by_key[i,k] for i in IDS for k in LABELS]
    for s in sample():
        for k in LABELS:
            r = by_key[s["id"],k]
            assert all(s[f]==r[f] for f in ("question","reference","answerable"))
    return chosen


def active_answers(inputs,answers):
    lookup = {(r["id"],r["label"]):h for h,r in inputs.items()}
    return [a for a in answers if lookup.get((a["id"],a["label"]))==a["input_hash"]]
