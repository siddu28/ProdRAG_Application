"""Generate only missing answers with the locked Groq settings."""
from collections import defaultdict
import csv
from itertools import zip_longest
import json
from pathlib import Path

from evals.answers.generate import connection, append, load, request, signature, QuotaReached

OUT = Path(__file__).resolve().parent/"results"


def frozen():
    cfg = json.loads((OUT/"run.json").read_bytes())["config"]
    assert cfg==json.loads((OUT.parents[1]/"answers/results/reduced/selected.json").read_bytes())
    with (OUT/"context.csv").open(encoding="utf8") as f:
        groups = {int(r["id"]):r["domain"] for r in csv.DictReader(f)}
    rows = json.loads((OUT/"inputs.json").read_bytes())
    assert len(rows)==len(groups)==30 and {r["id"] for r in rows}==set(groups)
    # Rotate documents so a partial judging run covers multiple subject areas.
    buckets = defaultdict(list)
    for r in rows:
        if r["answerable"]:
            buckets[groups[r["id"]]].append(r)
    ordered = [r for batch in zip_longest(*buckets.values()) for r in batch if r]
    ordered[1:1] = [r for r in rows if not r["answerable"]]
    return cfg,ordered


def main():
    cfg,rows = frozen()
    client = connection()
    done = {r["id"]:r for r in load("answers.jsonl",OUT)}
    for s in rows:
        args = dict(model=cfg["model"],messages=s["messages"],temperature=cfg["temperature"],
                    reasoning_effort=cfg["reasoning_effort"])
        key = signature([s["id"],s["label"],args])
        if s["id"] in done:
            assert done[s["id"]]["key"]==key and done[s["id"]]["input_hash"]==signature(s)
            continue
        answer,stats = request(client,**args)
        append("answers.jsonl",dict(id=s["id"],label=s["label"],key=key,input_hash=signature(s),
                                    answer=answer,**stats),OUT)
        print("Saved",s["id"],"requests remaining",stats["remaining_requests"],flush=True)
        if stats["remaining_requests"]=="0":
            break


if __name__=="__main__":
    try:
        main()
    except QuotaReached as e:
        print(e,flush=True)
