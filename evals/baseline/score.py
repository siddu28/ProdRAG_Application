"""Offline scoring against independent, half-open character spans in pilot.jsonl."""
import csv
import json
from math import log2
from statistics import mean
from pathlib import Path

import numpy as np

from evals.golden.build import HERE, digest, read_corpus
from evals.baseline.run import OUT, PILOT, passages


def judgments(sample, corpus, texts):
    spans, overlap, weights = [], {}, {}
    for e, excerpt in zip(sample["evidence"], sample["relevant_contexts"], strict=True):
        doc, start, end = e["document"], e["start"], e["end"]
        assert texts[doc][start:end] == excerpt
        positions = {i for i in range(start, end) if not texts[doc][i].isspace()}
        assert positions
        spans.append(positions)
        for i,p in corpus.items():
            if p["document"] != doc or p["end"] <= start or p["start"] >= end:
                continue
            common = {n for n in positions if p["start"] <= n < p["end"]}
            if common:
                overlap.setdefault(i,{})[len(spans)-1] = common
                weights[i] = max(weights.get(i,0),len(common)/len(positions))
    return spans,overlap,weights


def metrics(top, spans, overlap, relevant):
    flags = [i in relevant for i in top]
    hits = sum(flags)
    assert spans and relevant and len(set(top))==len(top)
    gain = [1/log2(n+2) for n in range(len(top))]
    coverage = []
    for j,span in enumerate(spans):
        found = set().union(*(overlap.get(i,{}).get(j,set()) for i in top))
        coverage.append(len(found)/len(span))
    return dict(recall=hits/len(relevant),precision=hits/len(top),hit=float(hits>0),
                mrr=1/(flags.index(True)+1) if hits else 0.,
                ndcg=sum(g*f for g,f in zip(gain,flags))/sum(gain[:len(relevant)]),
                evidence_coverage=mean(coverage),complete=float(min(coverage)==1))


def write_csv(name, rows):
    with (OUT/name).open("w",encoding="utf-8",newline="") as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def distribution(values):
    return {k:round(float(v),3) for k,v in zip(("mean","p50","p95"),[mean(values),*np.percentile(values,[50,95])])}


def score():
    run = json.loads((OUT/"run.json").read_bytes())
    assert run["meta"]["pilot_sha256"]==digest(PILOT.read_bytes())
    assert run["meta"]["manifest_sha256"]==digest((HERE/"manifest.json").read_bytes())
    docs,texts,chunks=read_corpus()
    corpus=passages(docs,texts,chunks)
    samples=[json.loads(line) for line in PILOT.read_bytes().splitlines()]
    assert [s["id"] for s in samples]==[r["id"] for r in run["queries"]]
    details, candidates, summaries = [], [], []
    groups = {}
    for s,r in zip(samples,run["queries"]):
        spans,overlap,weights=judgments(s,corpus,texts)
        relevant={i for i,w in weights.items() if w>=.20}
        assert bool(relevant)==s["answerable"]
        v,rr=r["vector_ids"],r["reranked_ids"]
        assert len(set(v))==15 and len(set(rr))==5 and set(rr)<=set(v)
        info = dict(id=s["id"],category=s["category"],document=s["domain"],question=s["question"],
                    answerable=s["answerable"],relevant_chunks=len(relevant))
        base = info.copy()
        for j,i in enumerate(v):
            pos=rr.index(i) if i in rr else None
            p=corpus[i]
            candidates.append(dict(id=s["id"],chunk=i,source=p["document"],start=p["start"],end=p["end"],
                                   vector_rank=j+1,cosine=r["cosine"][j],final_rank=pos+1 if pos is not None else "",
                                   rank_score=r["rerank_scores"][pos] if pos is not None else "",
                                   max_span_fraction=round(weights.get(i,0),5),relevant=i in relevant if spans else ""))
        for stage,ids,ks in [("vector",v,[1,3,5,10,15]),("reranked",rr,[1,3,5])]:
            if spans:
                for k in ks:
                    values=metrics(ids[:k],spans,overlap,relevant)
                    groups.setdefault((stage,k),[]).append(values)
                    details.append(dict(**base,stage=stage,k=k,**values))
            info[stage+"_first"] = next((j+1 for j,i in enumerate(ids) if i in relevant),"")
            for suffix,cutoff in [("5",5),("15",15)] if stage=="vector" else [("5",5)]:
                val=metrics(ids[:cutoff],spans,overlap,relevant) if spans else {}
                for key in ("recall","evidence_coverage","complete"):
                    info[stage+suffix+"_"+key]=val.get(key,"")
        info.update({k:v for k,v in r.items() if k.endswith(("_ms","_tokens"))})
        info.update(top_cosine=r["cosine"][0],top_rank_score=r["rerank_scores"][0])
        summaries.append(info)
    aggregate=[]
    for (stage,k),rows in groups.items():
        aggregate.append(dict(stage=stage,k=k,n=len(rows),**{m:round(mean(x[m] for x in rows),6) for m in rows[0]}))
    costs=[dict(metric=k,**distribution([r[k] for r in summaries])) for k in summaries[0] if k.endswith(("_ms","_tokens"))]
    for name,rows in [("metrics",aggregate),("performance",costs),("questions",summaries),
                      ("candidates",candidates),("per_question_metrics",details)]:
        write_csv(name+".csv",rows)
    return aggregate,costs,summaries,candidates


if __name__=="__main__":
    score()
