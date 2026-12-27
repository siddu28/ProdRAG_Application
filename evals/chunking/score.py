"""Match the baseline's chunk metrics and compare evidence under a common token cap."""
from collections import defaultdict
from statistics import mean
import csv
import json

from evals.chunking.corpus import BASE, OUT, SIZES, load, make
from evals.baseline.run import digest
from evals.baseline.score import judgments, metrics, distribution

BUDGET = 1200
ALL = (0,*SIZES)


def pack(tok,corpus,ids,budget):
    """Count a ranked context prefix. Map partial final text back to its source end."""
    pos=0
    selected={}
    for i in ids:
        p=corpus[i]
        prefix="CONTENT: "+p["source"]+"\n"
        encoded=tok.encode(prefix+p["text"]+"\n\n", add_special_tokens=False)
        n=len(encoded.ids)
        if pos+n<=budget:
            selected[i]=p["end"]
            pos+=n
        else:
            remaining=budget-pos
            if remaining>0:
                chars=encoded.offsets[remaining-1][1]-len(prefix)
                if chars>0:
                    selected[i]=p["start"]+chars
                    pos+=remaining
            break
    return pos,selected


def bounded(spans,overlap,ends):
    results=[]
    for j,span in enumerate(spans):
        covered={n for i,end in ends.items() for n in overlap.get(i,{}).get(j,()) if n<end}
        results.append(len(covered)/len(span))
    return {"coverage":mean(results),"complete":float(min(results)==1)}


def csv_file(name,records):
    with (OUT/(name+".csv")).open("w",encoding="utf8",newline="") as f:
        w=csv.DictWriter(f,fieldnames=records[0].keys(),lineterminator="\n")
        w.writeheader()
        for row in records:
            w.writerow({k:round(v,6) if isinstance(v,float) else v for k,v in row.items()})


def evaluate(sizes=ALL):
    tok,samples,data=load()
    original=json.loads((BASE/"run.json").read_bytes())["meta"]
    summaries=[]
    ranked=[]
    details=[]
    timings=[]
    candidates=[]
    for size in sizes:
        run=json.loads((OUT/f"run_{size}.json").read_bytes())
        meta=run["meta"]
        assert all(meta[key]==original[key] for key in ("pilot_sha256","manifest_sha256","embedding","reranker","versions"))
        corpus,stats=make(size,tok,data)
        assert digest(json.dumps(corpus,sort_keys=True).encode())==meta["corpus_hash"]
        groups=defaultdict(list)
        for s,row in zip(samples,run["queries"],strict=True):
            assert s["id"]==row["id"]
            spans,overlap,weights=judgments(s,corpus,data[1])
            relevant={i for i,w in weights.items() if w>=.20}
            assert bool(spans)==bool(relevant)==s["answerable"],(size,s["id"])
            v,r=row["vector_ids"],row["reranked_ids"]
            assert sorted(v)==sorted(r) and len(set(v))==15
            entry=dict(size=size,id=s["id"],category=s["category"],question=s["question"],answerable=bool(spans),
                       positives=len(relevant))
            for j,i in enumerate(v):
                p=corpus[i]
                candidates.append(dict(size=size,id=s["id"],chunk=i,document=p["document"],start=p["start"],end=p["end"],
                                       vector_rank=j+1,reranked_rank=r.index(i)+1,max_span_fraction=weights.get(i,0)))
            for stage,ids in (("vector",v),("reranked",r)):
                tokens,_=pack(tok,corpus,ids[:5],10**6)
                used,ends=pack(tok,corpus,ids,BUDGET)
                entry[stage+"_tokens"]=tokens
                entry[stage+"_budget_used"]=used
                entry[stage+"_budget_chunks"]=len(ends)
                entry[stage+"_rank"]=next((k+1 for k,i in enumerate(ids) if i in relevant),"")
                if spans:
                    for k in ([1,3,5,10,15] if stage=="vector" else [1,3,5]):
                        group=metrics(ids[:k],spans,overlap,relevant)
                        groups[stage,k].append(group)
                        if k==5:
                            entry[stage+"_coverage"]=group["evidence_coverage"]
                            entry[stage+"_complete"]=group["complete"]
                    fixed=bounded(spans,overlap,ends)
                    groups[stage,"budget"].append(fixed)
                    entry[stage+"_budget_coverage"]=fixed["coverage"]
                    entry[stage+"_budget_complete"]=fixed["complete"]
                else:
                    for suffix in ("coverage","complete","budget_coverage","budget_complete"):
                        entry[stage+"_"+suffix]=""
            entry.update({k:v for k,v in row.items() if k.endswith("_ms")})
            details.append(entry)
        part=[x for x in details if x["size"]==size]
        for (stage,k),records in groups.items():
            assert len(records)==18
            means={key:mean(r[key] for r in records) for key in records[0]}
            if k!="budget":
                ranked.append(dict(size=size,stage=stage,k=k,**means))
        for metric in ("embed_ms","search_ms","rerank_ms","total_ms","vector_tokens","reranked_tokens",
                       "vector_budget_used","reranked_budget_used","reranked_budget_chunks"):
            timings.append(dict(size=size,metric=metric,**distribution([x[metric] for x in part])))
        final=next(x for x in ranked if x["size"]==size and x["stage"]=="reranked" and x["k"]==5)
        summary=dict(size=size,collection=meta["collection"],**stats)
        summary.update({k:v for k,v in final.items() if k not in {"stage","k"}})
        for stage in ("vector","reranked"):
            fixed=groups[stage,"budget"]
            summary[stage+"_budget_coverage"]=mean(x["coverage"] for x in fixed)
            summary[stage+"_budget_complete"]=sum(x["complete"] for x in fixed)
        summary.update(avg_tokens=mean(x["reranked_tokens"] for x in part),
                       **distribution([x["total_ms"] for x in part]))
        summaries.append(summary)
    return dict(comparison=summaries,metrics=ranked,questions=details,performance=timings,candidates=candidates)


def export():
    tables=evaluate()
    for name,records in tables.items():
        csv_file(name,records)
    return tables


if __name__=="__main__":
    export()
