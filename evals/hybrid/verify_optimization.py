"""Verify the sweep, selective routing, saved top ten and paired development changes."""
import csv
import json
from pathlib import Path
import numpy as np

root = Path(__file__).parent/"results"


def main():
    sweep = json.loads((root/"sweep.json").read_bytes())
    assert len({tuple(g["args"]) for g in sweep["grid"]}) == 27
    truth = json.loads((root/"comparison_rankings.json").read_bytes())
    summary = json.loads((root/"optimization.json").read_bytes())
    assert len(truth) == len(sweep["rows"]) == 70
    for model in ("tiny","mini"):
        rows = json.loads((root/f"{model}.json").read_bytes())["rows"]
        assert len(rows) == 70
        for r,t in zip(rows,truth):
            assert r["id"] == t["id"] and len(set(r["ids"])) == len(r["logits"]) == 50
            assert np.isfinite(r["logits"]).all()
    with (root/"optimization.csv").open() as f:
        items = {(int(r["id"]),r["stage"]):r for r in csv.DictReader(f)}
    assert len(items) == 63*len(summary["results"])
    for r,t in zip(sweep["rows"],truth):
        if not t["relevant_ids"]:
            continue
        for stage in summary["results"]:
            item = items[t["id"],stage]
            ids = [int(i) for i in item["top10"].split()]
            assert len(set(ids)) == 10
            assert len(set(ids).intersection(t["relevant_ids"]))/len(t["relevant_ids"]) == float(item["recall"])
            if stage.endswith("-select"):
                base = stage.removesuffix("-select") if r["disagree"] else stage.split("-")[0]
                assert item["top10"] == items[t["id"],base]["top10"]
    draw = np.random.default_rng(42).integers(0,63,(10000,63))
    paired = {}
    for stage in summary["results"]:
        paired[stage] = {}
        for metric in ("recall","recall5","ndcg","evidence_coverage"):
            deltas = np.array([float(items[t["id"],stage][metric])-float(items[t["id"],"C"][metric])
                               for t in truth if t["relevant_ids"]])
            paired[stage][metric] = dict(better=int((deltas>0).sum()),worse=int((deltas<0).sum()),
                delta=float(deltas.mean()),interval=np.percentile(deltas[draw].mean(axis=1),[2.5,97.5]).tolist())
    (root/"paired.json").write_text(json.dumps(paired,indent=1)+"\n")
    print(len(items),"verified records",sum(r["disagree"] for r in sweep["rows"]),"selective calls")
    print(summary["timing"])


if __name__ == "__main__":
    main()
