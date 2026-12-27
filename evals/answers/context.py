"""RAGAS ID metrics on the actual packed chunks. Offline, development only."""
import os
os.environ["RAGAS_DO_NOT_TRACK"]="true"
import asyncio
import json
from ragas import SingleTurnSample
from ragas.metrics._context_precision import IDBasedContextPrecision
from ragas.metrics._context_recall import IDBasedContextRecall
from evals.answers.prepare import OUT,PRIOR,LABELS,inputs,build,pack,FINAL,BUDGET
from evals.chunking.score import judgments,bounded
from evals.development.score import export


async def main():
    precision,recall = IDBasedContextPrecision(), IDBasedContextRecall()
    tok,samples,data = inputs()
    state = json.loads((PRIOR/"run.json").read_bytes())
    rows = []
    for label in LABELS:
        corpus,stats = build(label,tok,data)
        run = state["runs"][label]
        assert stats["corpus_hash"]==run["corpus_hash"]
        for s,q in zip(samples,run["queries"],strict=True):
            assert s["id"]==q["id"]
            if not s["answerable"]:
                continue
            _,ends = pack(tok,corpus,q["reranked_ids"][:FINAL],BUDGET)
            spans,overlap,weights = judgments(s,corpus,data[1])
            refs = {str(i) for i,w in weights.items() if w>=.2}
            # A clipped chunk earns a hit only if the visible text still qualifies.
            ids = []
            for i,end in ends.items():
                visible = any(sum(x<end for x in positions)/len(spans[j])>=.2
                              for j,positions in overlap.get(i,{}).items())
                ids.append(str(i) if visible else f"miss-{i}")
            sample = SingleTurnSample(retrieved_context_ids=ids,reference_context_ids=sorted(refs))
            p = await precision.single_turn_ascore(sample)
            r = await recall.single_turn_ascore(sample)
            hits = len(set(ids)&refs)
            assert abs(p-hits/len(ids))<1e-6 and abs(r-hits/len(refs))<1e-6
            rows.append(dict(label=label,id=s["id"],precision=p,recall=r,hits=hits,
                             retrieved=len(ids),relevant=len(refs),**bounded(spans,overlap,ends)))
    assert len(rows)==189
    export(dict(context=rows),OUT)


if __name__=="__main__":
    asyncio.run(main())
