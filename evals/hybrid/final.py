"""Phase 6: fixed retrieval comparison, no tuning or live app writes."""
import os
os.environ.update(LOCAL_RAG="true", RAGAS_DO_NOT_TRACK="true", LOGFIRE_IGNORE_NO_CONFIG="1")
import json
from pathlib import Path
from time import perf_counter
from unittest.mock import patch
from contextlib import closing

from evals.development.run import inputs
from evals.hybrid.optimize import dataset, DEV, digest, TARGET, settings, QdrantClient, models, read_points
from evals.chunking.run import question, _get_ranker, embed_query
from evals.baseline.score import judgments, metrics
from evals.chunking.score import pack, bounded
from app.services.retrieval import hybrid, ranking_service

OUT = Path(__file__).parent/"results"/"final"
ARCHIVE = OUT.parents[2]/"heldout"/"results"
# Fixed answer subset by category and domain, plus every negative.
SUBSET = [9, 14, 27, 53, 61, 72, 92, 96, 97]


def retrieve(client, corpus, ranker, q):
    dense = question(q, client, "eval_recursive_256", ranker, corpus, 30)
    flt = models.Filter(should=[models.IsEmptyCondition(is_empty=models.PayloadField(key="workspace"))])
    start = perf_counter()
    vector = embed_query(q)
    with patch.object(settings,"HYBRID_COLLECTION",TARGET),patch.object(settings,"RERANK_MODE","off"):
        hits, _ = hybrid.search(client,q,vector,flt,30,None)
    ms = 1000*(perf_counter()-start)
    ids = [p.id for p in hits]
    assert len(set(ids)) == 30 and all(p.payload == corpus[p.id] for p in hits)
    start = perf_counter()
    terms = hybrid.sparse(next(hybrid.encoder().query_embed(q)))
    leaders = client.query_batch_points(collection_name=TARGET,requests=[
        models.QueryRequest(query=v,using=name,filter=flt,limit=1,with_payload=False)
        for name,v in (("dense",vector),("bm25",terms))])
    disagree = not all(r.points for r in leaders) or leaders[0].points[0].id != leaders[1].points[0].id
    selective = ids[:10]
    if disagree:
        docs = {corpus[i]["source"]+"\n"+corpus[i]["text"]:i for i in ids[:20]}
        assert len(docs)==20
        with patch.object(ranking_service.logfire,"warning",side_effect=RuntimeError("MiniLM failed")):
            selective = [docs[t] for t in ranking_service.rerank_mini(q,list(docs),10)]
    extra = 1000*(perf_counter()-start)
    return dict(dense=(dense["reranked_ids"][:10],dense["total_ms"]),hybrid=(ids[:10],ms),
                selective=(selective,ms+extra)),disagree


def main():
    OUT.mkdir(exist_ok=True)
    tok, dev, data = inputs()
    _,corpus,_ = dataset()
    test = list(map(json.loads,(DEV.parent/"test.jsonl").read_bytes().splitlines()))
    previous = json.loads((ARCHIVE/"run.json").read_bytes())
    assert previous["test_hash"] == digest((DEV.parent/"test.jsonl").read_bytes())
    assert len(test)==30 and sum(t["answerable"] for t in test)==27
    assert not {s["id"] for s in dev} & {s["id"] for s in test}
    assert settings.QDRANT_URL=="http://127.0.0.1:6333" and __debug__
    state = OUT/"retrieved.json"
    rows = json.loads(state.read_bytes()) if state.exists() else []
    assert [r["id"] for r in rows]==[t["id"] for t in test[:len(rows)]]
    if len(rows)==30:
        return
    ranker = _get_ranker()
    ranking_service.mini_model()
    with closing(QdrantClient(url=settings.QDRANT_URL,timeout=60)) as client:
        for collection in (TARGET,"eval_recursive_256"):
            assert {i:p.payload for i,p in read_points(client,collection).items()}==corpus
        retrieve(client,corpus,ranker,"Warm up document retrieval")
        for s in test[len(rows):]:
            result,disagree = retrieve(client,corpus,ranker,s["question"])
            spans,overlap,weights = judgments(s,corpus,data[1])
            refs = sorted(i for i,w in weights.items() if w>=.2)
            row = dict(id=s["id"],answerable=s["answerable"],disagree=disagree,refs=refs)
            for name,(ids,ms) in result.items():
                used,ends = pack(tok,corpus,ids,2400)
                valid = [i if any(sum(x<end for x in positions)/len(spans[j])>=.2
                         for j,positions in overlap.get(i,{}).items()) else -1-i for i,end in ends.items()]
                scores = {}
                if refs:
                    scores = metrics(ids,spans,overlap,set(refs))
                    scores.update(bounded(spans,overlap,ends))
                    scores["recall5"] = metrics(ids[:5],spans,overlap,set(refs))["recall"]
                row[name] = dict(ids=ids,ms=round(ms,3),tokens=used,ends=ends,visible=valid,**scores)
            rows.append(row)
            tmp = state.with_suffix(".tmp")
            tmp.write_text(json.dumps(rows,indent=1))
            tmp.replace(state)
            print(len(rows),s["id"],disagree,flush=True)


if __name__ == "__main__":
    main()

