"""Score the full Phase 6 grid. Keep ranking metrics separate from packed evidence."""
from collections import defaultdict
from functools import lru_cache
import json
from statistics import mean
import numpy as np

from evals.chunking.score import bounded, distribution, judgments, metrics, pack
from evals.development.score import export, GROUPS, FIELDS
from evals.retrieval.run import OUT, LABELS, DEPTHS, FINAL, BUDGETS, load_inputs


class CachedTokenizer:
    def __init__(self,tok):
        self.encode = lru_cache(maxsize=2048)(tok.encode)


def measure():
    tok,samples,data,prior,corpora = load_inputs()
    tok = CachedTokenizer(tok)
    state = json.loads((OUT/"run.json").read_bytes())
    assert all(state["meta"][k]==v for k,v in prior["meta"].items() if k not in ("utc","order"))
    runs = state["runs"]
    assert len(runs)==len(LABELS)*len(DEPTHS)
    contexts, rankings, checks = defaultdict(list), defaultdict(list), []
    for label in LABELS:
        corpus = corpora[label]
        control = prior["runs"][label]
        for i,s in enumerate(samples):
            spans,overlap,weights = judgments(s,corpus,data[1])
            relevant = {j for j,w in weights.items() if w>=.2}
            assert bool(spans)==bool(relevant)==s["answerable"]
            prev = control["queries"][i]
            for depth in DEPTHS:
                run = runs[f"{label}-{depth}"]
                assert run["collection"]==control["collection"] and run["corpus_hash"]==control["corpus_hash"]
                assert len(run["queries"])==len(samples)
                row = run["queries"][i]
                assert prev["id"]==s["id"]==row["id"]
                v,r = row["vector_ids"],row["reranked_ids"]
                assert len(set(v))==len(v)==depth and sorted(v)==sorted(r)
                if depth==15:
                    checks.append(dict(label=label,id=s["id"],vector_match=v==prev["vector_ids"],
                                       reranked_match=r==prev["reranked_ids"]))
                for stage,ids in (("vector",v),("reranked",r)):
                    ms = row["embed_ms"]+row["search_ms"]
                    if stage=="reranked":
                        ms += row["rerank_ms"]
                    for k in FINAL:
                        policy = (label,depth,stage,k)
                        common = dict(id=s["id"],pilot=s["pilot"],answerable=s["answerable"],ms=ms)
                        if spans:
                            rankings[policy].append(dict(common,**metrics(ids[:k],spans,overlap,relevant)))
                        for budget in (0,*BUDGETS):
                            used,ends = pack(tok,corpus,ids[:k],budget or 10**6)
                            assert 0<used<=(budget or 10**6) and 1<=len(ends)<=k
                            result = dict(common,tokens=used,chunks=len(ends))
                            if spans:
                                result.update(bounded(spans,overlap,ends))
                                if not budget:
                                    assert result["coverage"]==rankings[policy][-1]["evidence_coverage"]
                            contexts[policy+(budget,)].append(result)
    return rankings,contexts,checks


def paired(ref,rows,draw):
    assert [r["id"] for r in ref]==[r["id"] for r in rows]
    delta = np.array([b["coverage"]-a["coverage"] for a,b in zip(ref,rows)])
    low,high = np.percentile(delta[draw].mean(axis=1),[2.5,97.5])
    return dict(gain=float(delta.mean()),lower=float(low),upper=float(high),
                better=int(sum(delta>0)),equal=int(sum(delta==0)),worse=int(sum(delta<0)))


def describe(policy):
    label,depth,stage,k = policy[:4]
    return dict(label=label,depth=depth,stage=stage,k=k)


def analyze():
    rankings,contexts,checks = measure()
    output = dict(controls=checks,ranking=[],comparison=[],questions=[])
    for policy,values in contexts.items():
        output["questions"].extend(dict(**describe(policy),budget=policy[-1],**r) for r in values)
    for group,(count,n) in GROUPS.items():
        def include(r):
            return group=="development70" or r["pilot"]==(group=="pilot20")
        draw = np.random.default_rng(2026).integers(n,size=(10000,n))
        ref = [r for r in contexts["448/0",15,"reranked",5,0] if include(r) and r["answerable"]]
        for policy,values in rankings.items():
            a = [r for r in values if include(r)]
            assert len(a)==n
            output["ranking"].append(dict(group=group,**describe(policy),n=n,
                **{f:mean(x[f] for x in a) for f in FIELDS}))
        for policy,values in contexts.items():
            rows = [r for r in values if include(r)]
            a = [r for r in rows if r["answerable"]]
            assert len(rows)==count and len(a)==n
            output["comparison"].append(dict(group=group,**describe(policy),budget=policy[-1],n=n,
                coverage=mean(r["coverage"] for r in a),full=sum(int(r["complete"]) for r in a),
                tokens=mean(r["tokens"] for r in rows),chunks=mean(r["chunks"] for r in rows),
                **distribution([r["ms"] for r in rows]),**paired(ref,a,draw)))
    export(output,OUT)


if __name__=="__main__":
    analyze()
