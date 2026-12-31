"""Build the aggregate-only Atlas snapshot from the checked-in offline studies."""
import csv
import json
from statistics import mean
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVAL = ROOT.parent / "evals"


def read(path):
    return json.loads((EVAL / path).read_text(encoding="utf-8"))


def rows(path):
    with (EVAL / path).open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def fields(row, keys):
    return {k: float(row[k]) for k in keys.split() if row.get(k)}


def snapshot():
    samples = read("golden/golden_dataset.json")["rag_samples"]
    selected = read("answers/results/reduced/selected.json")
    final = read("hybrid/results/final/summary.json")
    methods = {"dense": "Dense + FlashRank", "hybrid": "Hybrid RRF", "selective": "Hybrid + selective MiniLM"}
    assert (selected["chunk_tokens"], selected["overlap_tokens"]) == (256, 32)
    assert len(samples) == 100 and sum(r["split"] == "test" for r in samples) == final["questions"] == 30
    assert sum(r["answerable"] and r["split"] == "test" for r in samples) == final["answerable"] == 27
    assert sum(r["answerable"] and r["split"] == "development" for r in samples) == 63
    base = dict(documents=len(read("golden/manifest.json")["files"]), questions=len(samples),
                test=final["questions"], answerable=final["answerable"], judged=len(final["matched_ids"]),
                selected=f'{selected["chunk_tokens"]}/{selected["overlap_tokens"]}',
                budget=selected["context_budget_bge_tokens"], reranked=final["reranked"])
    data = {}
    def add(stage, label, **values):
        data.setdefault(stage, []).append(dict(label=label, **values))

    ranked = "recall precision hit mrr ndcg"
    for r in rows("baseline/results/metrics.csv"):
        add("Baseline", f'{r["stage"].title()} · K={r["k"]}', **fields(r, ranked+" evidence_coverage complete"))
    for study, title in [("chunking","Pilot"),("development","Chunk size"),("overlap","Overlap")]:
        for r in rows(study+"/results/comparison.csv"):
            if r.get("group","development70")!="development70":
                continue
            size=r["size"]
            label="Original" if size=="0" else size if "/" in size else f"{size}/{int(size)//8}"
            add(title,label,**fields(r,ranked+" evidence_coverage complete p50 p95 actual_overlap chunks"),
                tokens=float(r.get("tokens") or r["avg_tokens"]))
    for r in rows("fine_overlap/results/comparison.csv"):
        if r["group"] in ("development70","boundary12"):
            add("Fine overlap" if r["group"]=="development70" else "Boundary probes",r["label"],
                **fields(r,ranked+" coverage tokens p50 p95"),complete=int(r["full"])/int(r["n"]),
                actual_overlap=float(r["actual"]),chunks=int(r["index_chunks"]))
    tuning=[]
    for r in rows("retrieval/results/comparison.csv"):
        if r["group"]=="development70":
            tuning.append([r["label"],r["stage"],int(r["depth"]),int(r["k"]),int(r["budget"]),
                           float(r["coverage"]),int(r["full"])/int(r["n"]),float(r["tokens"]),float(r["p50"]),float(r["p95"])])
    assert len(tuning)==384
    scores=rows("answers/results/reduced/metrics.csv")
    contexts=rows("answers/results/reduced/context.csv")
    answers=rows("answers/results/reduced/answers.csv")
    assert all(int(r["n"])==18 for r in scores)
    for label in ["448/16","256/32"]:
        packed=[r for r in contexts if r["label"]==label]
        generated=[r for r in answers if r["label"]==label]
        assert len(packed)==18 and len(generated)==20
        add("Finalists",label,**{r["metric"]:float(r[label]) for r in scores},
            id_precision=mean(float(r["precision"]) for r in packed),
            id_recall=mean(float(r["recall"]) for r in packed),
            coverage=mean(float(r["coverage"]) for r in packed),
            input_tokens=mean(int(r["input_tokens"]) for r in generated),
            output_tokens=mean(int(r["output_tokens"]) for r in generated))
    held=rows("heldout/results/metrics.csv")
    add("Validation","256/32 · Dense + FlashRank",**{r["metric"]:float(r["mean"]) for r in held})
    cases=rows("hybrid/results/final/metrics.csv")
    for key,label in methods.items():
        r=final["results"][key]
        test=[c for c in cases if c["method"]==key]
        assert len(test)==30 and r["answers"]==9
        assert sorted(int(c["id"]) for c in test if all(c[m] for m in r["ragas"]))==sorted(final["matched_ids"])
        add("Hybrid",label,**{k:v for k,v in r.items() if isinstance(v,float)})
        add("Judge sample",label,**r["ragas"])
        add("Speed",label,**r["retrieval_ms"],**r["usage"])
    changes=[]
    for c in cases:
        if c["method"]!="dense" or not c["recall"]:
            continue
        values=[float(next(t["recall"] for t in cases if t["id"]==c["id"] and t["method"]==m)) for m in methods]
        if values[0]!=values[1]:
            changes.append([int(c["id"]),*values])
    assert [x[0] for x in changes]==[9,44]
    return dict(meta=base,studies=data,tuning=tuning,changes=changes)


if __name__=="__main__":
    output=ROOT/"src/lib/evaluation.json"
    output.write_text(json.dumps(snapshot(),ensure_ascii=False,separators=(",",":"),allow_nan=False)+"\n",encoding="utf8")
