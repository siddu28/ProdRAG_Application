"""Offline analysis of all 70 development questions and the 50 new ones."""
import csv
import json
from pathlib import Path
from statistics import mean
import numpy as np

from evals.development.run import ALL, DEV, OUT, PILOT_RUNS, digest, inputs, make
from evals.chunking.score import BUDGET, bounded, distribution, judgments, metrics, pack

GROUPS = {"new50": (50,45), "development70": (70,63), "pilot20": (20,18)}
CUTOFFS = {"vector": (1,3,5,10,15), "reranked": (1,3,5)}
FIELDS = ("recall","precision","hit","mrr","ndcg","evidence_coverage","complete")
COSTS = ("embed_ms","search_ms","rerank_ms","total_ms","vector_tokens","reranked_tokens",
         "vector_budget_used","reranked_budget_used","reranked_budget_chunks")


def raw(directory=OUT, sizes=ALL, build=make, pilot_runs=PILOT_RUNS):
    tok,samples,data=inputs()
    runs=json.loads((directory/"run.json").read_bytes())
    assert runs["meta"]["development_sha256"]==digest(DEV.read_bytes())
    assert runs["meta"]["manifest_sha256"]==digest((DEV.parent/"manifest.json").read_bytes())
    details, scores, candidates = [], [], []
    for size in sizes:
        run=runs["runs"][str(size)]
        corpus,_=build(size,tok,data)
        assert digest(json.dumps(corpus,sort_keys=True).encode())==run["corpus_hash"]
        if pilot_runs is not None:
            pilot=json.loads((pilot_runs/f"run_{size}.json").read_bytes())
            prior={r["id"]:r for r in pilot["queries"]}
        for s,row in zip(samples,run["queries"],strict=True):
            assert s["id"]==row["id"]
            if pilot_runs is not None and s["pilot"]:
                assert all(row[k]==prior[s["id"]][k] for k in ("vector_ids","reranked_ids"))
            spans,overlap,weights=judgments(s,corpus,data[1])
            relevant={i for i,w in weights.items() if w>=.2}
            assert bool(spans)==bool(relevant)==s["answerable"]
            v,r=row["vector_ids"],row["reranked_ids"]
            assert len(set(v))==len(v)==15 and sorted(v)==sorted(r)
            src=s["domain"]
            fmt=Path(data[0][src]["path"]).suffix[1:]
            entry=dict(size=size,id=s["id"],pilot=s["pilot"],answerable=s["answerable"],
                       document=src,format=fmt,category=s["category"],question=s["question"])
            for j,i in enumerate(v):
                p=corpus[i]
                candidates.append(dict(size=size,id=s["id"],chunk=i,document=p["document"],start=p["start"],
                    end=p["end"],vector_rank=j+1,reranked_rank=r.index(i)+1,max_span_fraction=weights.get(i,0)))
            for stage,ids in (("vector",v),("reranked",r)):
                used,ends=pack(tok,corpus,ids,BUDGET)
                assert 0<used<=BUDGET
                entry[stage+"_tokens"]=pack(tok,corpus,ids[:5],10**6)[0]
                entry[stage+"_budget_used"]=used
                entry[stage+"_budget_chunks"]=len(ends)
                entry[stage+"_rank"]=next((j for j,i in enumerate(ids,1) if i in relevant),"")
                if not spans:
                    continue
                for k in CUTOFFS[stage]:
                    vals=metrics(ids[:k],spans,overlap,relevant)
                    scores.append(dict(size=size,id=s["id"],pilot=s["pilot"],stage=stage,k=k,**vals))
                    if k==5:
                        entry.update({stage+"_"+key:val for key,val in vals.items()})
                    if k==15:
                        entry["vector15_coverage"]=vals["evidence_coverage"]
                entry.update({stage+"_budget_"+key:val for key,val in bounded(spans,overlap,ends).items()})
            entry.update({k:v for k,v in row.items() if k.endswith("_ms")})
            details.append(entry)
    return details,scores,candidates


def paired(a,b,draw):
    assert [r["id"] for r in a]==[r["id"] for r in b]
    for key in ("reranked_evidence_coverage","reranked_budget_coverage"):
        delta=np.array([y[key]-x[key] for x,y in zip(a,b)])
        low,high=np.percentile(delta[draw].mean(axis=1),[2.5,97.5])
        yield dict(reference=a[0]["size"],size=b[0]["size"],metric=key,gain=float(delta.mean()),
                   lower=float(low),upper=float(high),better=int(sum(delta>0)),
                   equal=int(sum(delta==0)),worse=int(sum(delta<0)))


def analyze(records=None, sizes=ALL, references=(0,256)):
    details,scores,candidates=raw() if records is None else records
    out=dict(questions=details,per_question=scores,candidates=candidates,
             comparison=[],metrics=[],performance=[],segments=[],paired=[])
    for group,(count,n) in GROUPS.items():
        def include(x):
            return group=="development70" or x["pilot"]==(group=="pilot20")
        draw=np.random.default_rng(2026).integers(n,size=(10000,n))
        answers={}
        for size in sizes:
            rows=[x for x in details if include(x) and x["size"]==size]
            a=answers[size]=[x for x in rows if x["answerable"]]
            assert len(rows)==count and len(a)==n
            key=dict(group=group,size=size)
            for stage,ks in CUTOFFS.items():
                for k in ks:
                    subset=[x for x in scores if x["stage"]==stage and x["k"]==k and x["size"]==size and include(x)]
                    assert len(subset)==n
                    out["metrics"].append(dict(**key,stage=stage,k=k,n=n,
                        **{f:mean(x[f] for x in subset) for f in FIELDS}))
            for metric in COSTS:
                out["performance"].append(dict(**key,metric=metric,n=count,
                    **distribution([x[metric] for x in rows])))
            for dimension in ("category","format","document"):
                for label in sorted({x[dimension] for x in a}):
                    subset=[x for x in a if x[dimension]==label]
                    out["segments"].append(dict(**key,dimension=dimension,label=label,n=len(subset),
                        **{f:mean(x[f] for x in subset) for f in ("vector_evidence_coverage",
                        "reranked_evidence_coverage","reranked_budget_coverage","reranked_complete","reranked_recall")}))
            out["comparison"].append(dict(**key,answerable=n,
                **{f:mean(x["reranked_"+f] for x in a) for f in FIELDS},
                full_count=sum(int(x["reranked_complete"]) for x in a),
                budget_coverage=mean(x["reranked_budget_coverage"] for x in a),
                budget_full_count=sum(int(x["reranked_budget_complete"]) for x in a),
                vector5_coverage=mean(x["vector_evidence_coverage"] for x in a),
                vector15_coverage=mean(x["vector15_coverage"] for x in a),
                tokens=mean(x["reranked_tokens"] for x in rows),
                **distribution([x["total_ms"] for x in rows])))
        for ref in references:
            for size in sizes:
                if size!=ref:
                    out["paired"].extend(dict(group=group,**p) for p in paired(answers[ref],answers[size],draw))
    return out


def export(results=None, directory=OUT):
    if results is None:
        results=analyze()
    for name,rows in results.items():
        keys=list(dict.fromkeys(k for r in rows for k in r))
        with (directory/(name+".csv")).open("w",encoding="utf8",newline="") as f:
            writer=csv.DictWriter(f,fieldnames=keys,lineterminator="\n")
            writer.writeheader()
            for r in rows:
                writer.writerow({k:round(v,6) if isinstance(v,float) else v for k,v in r.items()})
    return results


if __name__=="__main__":
    export()
