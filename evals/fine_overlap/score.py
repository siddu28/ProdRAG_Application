"""Score unique evidence under the same 2,400-token cap as Phase 6."""
from collections import defaultdict
import json
from statistics import mean
import numpy as np

from evals.development.score import export
from evals.chunking.score import bounded, distribution, judgments, metrics, pack
from evals.retrieval.score import CachedTokenizer, paired
from evals.overlap.score import repeated_fraction
from evals.fine_overlap.run import (OUT, PRIOR, LABELS, CONTROLS, DEPTH, FINAL, BUDGET,
                                    inputs, build, digest)
from evals.fine_overlap.probes import probes


def score_one(tok,corpus,texts,s,row):
    assert row["id"]==s["id"]
    v,r = row["vector_ids"],row["reranked_ids"]
    assert len(set(v))==len(v)==DEPTH and sorted(v)==sorted(r)
    used,ends = pack(tok,corpus,r[:FINAL],BUDGET)
    assert 0<used<=BUDGET
    chunks = [dict(corpus[j],end=end) for j,end in ends.items()]
    result = dict(id=s["id"],document=s["domain"],question=s["question"],answerable=s["answerable"],
                  anchor=s.get("anchor",""),pilot=s.get("pilot",""),tokens=used,chunks=len(chunks),
                  repeated=repeated_fraction(chunks),ms=row["embed_ms"]+row["search_ms"]+row["rerank_ms"])
    if s["answerable"]:
        spans,overlap,weights = judgments(s,corpus,texts)
        relevant = {i for i,w in weights.items() if w>=.2}
        ranked = metrics(r[:FINAL],spans,overlap,relevant)
        result.update(bounded(spans,overlap,ends),vector_coverage=metrics(v,spans,overlap,relevant)["evidence_coverage"],
                      top10_coverage=ranked["evidence_coverage"],recall=ranked["recall"],
                      precision=ranked["precision"],mrr=ranked["mrr"],ndcg=ranked["ndcg"])
        if "anchor" in s:
            result["single_chunk"] = any(all(set(parts.get(j,()))==span for j,span in enumerate(spans))
                                         for parts in overlap.values())
    return result


def analyze():
    tok,dev,data = inputs()
    extra = probes(data[1])
    corpora = {k:build(k,tok,data) for k in LABELS}
    tok = CachedTokenizer(tok)
    prior = json.loads((PRIOR/"run.json").read_bytes())
    out = dict(comparison=[],questions=[],paired=[])
    groups = defaultdict(dict)
    for filename,samples in (("run",dev),("boundary",extra)):
        state = json.loads((OUT/(filename+".json")).read_bytes())
        assert digest(json.dumps(samples,sort_keys=True).encode())==state["meta"]["sample_hash"]
        for label in LABELS:
            run = state["runs"][label]
            corpus,stats = corpora[label]
            assert all(run[k]==v for k,v in stats.items())
            if filename=="run" and label in CONTROLS:
                assert run["queries"]==prior["runs"][label+"-30"]["queries"]
            items = []
            for s,row in zip(samples,run["queries"],strict=True):
                q = score_one(tok,corpus,data[1],s,row)
                if s.get("anchor")==label:
                    assert any(p["document"]==s["domain"] and p["end"]==s["cut"] for p in corpus.values())
                    assert not q["single_chunk"],s["id"]
                entry = dict(label=label,source=filename,origin=run["origin"],**q)
                out["questions"].append(entry)
                items.append(entry)
            if filename=="run":
                groups["development70"][label] = items
                groups["beyond_pilot50"][label] = [r for r in items if not r["pilot"]]
            else:
                groups["boundary12"][label] = items
                for anchor in CONTROLS:
                    groups["break_"+anchor][label] = [r for r in items if r["anchor"]==anchor]
    for name,by_label in groups.items():
        answers = {k:[q for q in rows if q["answerable"]] for k,rows in by_label.items()}
        n = len(answers["448/0"])
        draw = np.random.default_rng(2026).integers(n,size=(10000,n))
        for label,rows in by_label.items():
            a = answers[label]
            stats = corpora[label][1]
            out["comparison"].append(dict(group=name,label=label,n=n,origin=rows[0]["origin"],
                actual=stats["mean_overlap"],index_chunks=stats["chunks"],
                full=sum(int(r["complete"]) for r in a),
                single=sum(r["single_chunk"] for r in a) if "single_chunk" in a[0] else "",
                **{f:mean(r[f] for r in a) for f in ("coverage","vector_coverage","top10_coverage",
                                                       "recall","precision","mrr","ndcg")},
                **{f:mean(r[f] for r in rows) for f in ("tokens","repeated","chunks")},
                **distribution([r["ms"] for r in rows])))
            for ref in CONTROLS:
                if label!=ref:
                    out["paired"].append(dict(group=name,reference=ref,label=label,**paired(answers[ref],a,draw)))
    export(out,OUT)
    (OUT/"probes.json").write_text(json.dumps(extra,indent=2,ensure_ascii=False),encoding="utf8")


if __name__=="__main__":
    analyze()
