"""Confirm the shortlisted native RRF policy with its own MiniLM batch order."""
from evals.hybrid.optimize import OUT, dataset, measure, summarize, json
from evals.hybrid.baseline import distribution


def main():
    samples, _, labels = dataset()
    scored = {r["id"]:r for r in json.loads((OUT/"confirm.json").read_bytes())["rows"]}
    sweep = json.loads((OUT/"sweep.json").read_bytes())["rows"]
    old = json.loads((OUT/"comparison_rankings.json").read_bytes())
    assert set(scored) == {r["id"] for r in sweep if r["disagree"]}
    results, changes = [], []
    for s,p in zip(samples,old,strict=True):
        assert s["id"] == p["id"]
        ids = p["C"]["ids"][:20]
        if s["id"] in scored:
            item = scored[s["id"]]
            assert item["ids"] == ids
            logits = dict(zip(ids,item["logits"],strict=True))
            ids = sorted(ids,key=lambda i:-logits[i])
        if s["answerable"]:
            current = measure(s,ids,labels[s["id"]])
            baseline = measure(s,p["C"]["ids"],labels[s["id"]])
            if current["recall"] != baseline["recall"]:
                changes.append((s["id"],current["recall"]-baseline["recall"]))
            results.append(current)
    latency = [r["timing"][-1]["ms"] for r in scored.values()]
    report = dict(scores=summarize(results), recall_changes=changes, selected=len(scored),
                  rerank_ms=distribution(latency), amortized_ms=distribution(latency+[0]*(70-len(scored))))
    (OUT/"confirmed.json").write_text(json.dumps(report,indent=2)+"\n")
    print(report)

if __name__ == "__main__":
    main()
