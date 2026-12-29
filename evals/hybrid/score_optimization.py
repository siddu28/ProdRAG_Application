"""Score the controlled reranker replay and keep all individual rankings."""
import csv
from evals.hybrid.optimize import OUT, dataset, measure, summarize, fuse, json
from evals.hybrid.baseline import distribution

def main():
    samples, _, labels = dataset()
    sweep = json.loads((OUT/"sweep.json").read_bytes())
    old = json.loads((OUT/"comparison_rankings.json").read_bytes())
    models = {k:json.loads((OUT/f"{k}.json").read_bytes())["rows"] for k in ("tiny","mini")}
    scores, details, times = {}, [], {}
    for i,(sample,r,prior) in enumerate(zip(samples,sweep["rows"],old,strict=True)):
        assert sample["id"] == r["id"] == prior["id"]
        orders = {k:prior[k]["ids"] for k in "ABCDE"}
        for name,args,depths in [("native",None,(20,30)),("short",sweep["grid"][0]["args"],(20,)),("wide",(50,50,10),(20,30,50))]:
            pool = prior["C"]["ids"] if name == "native" else fuse(r,*args)[:50]
            orders[name] = pool
            for model,results in models.items():
                row = results[i]
                assert row["id"] == r["id"]
                logits = dict(zip(row["ids"],row["logits"],strict=True))
                for depth in depths:
                    assert len(pool) >= depth and set(pool[:depth]) <= logits.keys()
                    stage = f"{name}-{model}-{depth}"
                    ranked = sorted(pool[:depth],key=lambda j:-logits[j])
                    orders[stage] = ranked
                    orders[stage+"-select"] = ranked if r["disagree"] else pool
                    if name == "short":
                        assert row["ids"][:depth] == pool[:depth]
                        elapsed = row["timing"][depth//10-1]
                        assert elapsed["count"]==depth
                        for k in ("ms","cpu_ms"):
                            times.setdefault(stage+"-"+k,[]).append(elapsed[k])
                            times.setdefault(stage+"-select-"+k,[]).append(elapsed[k] if r["disagree"] else 0)
        if sample["answerable"]:
            for stage,order in orders.items():
                record = measure(sample, order, labels[r["id"]])
                scores.setdefault(stage,[]).append(record)
                details.append(dict(stage=stage,**record, top10=" ".join(map(str,order[:10]))))
    summary = {stage:summarize(items) for stage,items in scores.items()}
    control = json.loads((OUT/"comparison.json").read_bytes())["results"]
    for stage in "ABCDE":
        for metric in ("recall","mrr","ndcg","evidence_coverage"):
            assert abs(summary[stage]["all"][metric]-control[stage]["10"][metric]) < 1e-6
    for stage,values in summary.items():
        print(stage, *(round(values["all"][k],4) for k in ("recall5","recall","ndcg","mrr","evidence_coverage")),
              *(round(values[g]["recall"],4) for g in ("identifier","paraphrase")))
    report = dict(results=summary, timing={k:distribution(v) for k,v in times.items()})
    (OUT/"optimization.json").write_text(json.dumps(report,indent=1)+"\n")
    with (OUT/"optimization.csv").open("w",newline="") as f:
        w = csv.DictWriter(f,fieldnames=list(details[0]),lineterminator="\n")
        w.writeheader()
        w.writerows(details)

if __name__ == "__main__":
    main()
