"""Isolated runs. Each finished experiment is saved before starting the next one."""
import json
import logging
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path
from time import perf_counter
from uuid import uuid4

from evals.chunking.corpus import BASE, OUT, SIZES, load, make
from evals.baseline.run import (QdrantClient, models, settings, timed, index, get_embedding_model,
                                embed_texts, embed_query, _get_ranker, RerankRequest, digest)


def question(q,client,name,ranker,corpus,limit=15):
    filters=models.Filter(should=[models.IsEmptyCondition(is_empty=models.PayloadField(key="workspace"))])
    start=perf_counter()
    vector,embed=timed(embed_query,q)
    response,search=timed(client.query_points,collection_name=name,query=vector,query_filter=filters,
                          limit=limit,with_payload=True)
    ids=[p.id for p in response.points]
    docs=[dict(id=p.id,text=p.payload["source"]+"\n"+p.payload["text"]) for p in response.points]
    ranked,rerank=timed(ranker.rerank,RerankRequest(query=q,passages=docs))
    total=round(1000*(perf_counter()-start),3)
    order=[p["id"] for p in ranked]
    assert len(set(ids))==limit and sorted(order)==sorted(ids)
    assert all(p.payload==corpus[p.id] for p in response.points)
    return dict(vector_ids=ids,reranked_ids=order,cosine=[float(p.score) for p in response.points],
                rerank_scores=[float(p["score"]) for p in ranked],embed_ms=embed,search_ms=search,
                rerank_ms=rerank,total_ms=total)


def embed(corpus):
    vectors=[]
    # Limit peak ONNX memory on the local Windows machine.
    for i in range(0,len(corpus),4):
        vectors.extend(embed_texts([corpus[j]["text"] for j in range(i,min(i+4,len(corpus)))]))
        if i%100==0:
            print(len(vectors),"/",len(corpus),flush=True)
    assert len(vectors)==len(corpus) and all(len(v)==384 for v in vectors)
    return vectors


def main():
    logging.getLogger("httpx").setLevel(logging.WARNING)
    OUT.mkdir(parents=True,exist_ok=True)
    tok,samples,data=load()
    base=json.loads((BASE/"run.json").read_bytes())
    assert settings.QDRANT_URL=="http://127.0.0.1:6333"
    client=QdrantClient(url=settings.QDRANT_URL,timeout=30)
    get_embedding_model()
    ranker=_get_ranker()
    assert Path(ranker.model_dir).name==base["meta"]["reranker"]
    assert all(version(pkg)==v for pkg,v in base["meta"]["versions"].items())
    for size in (0,*SIZES):
        path=OUT/f"run_{size}.json"
        if path.exists():
            print("Already saved",path,flush=True)
            continue
        (corpus,stats),split_ms=timed(make,size,tok,data)
        assert not stats["duplicates"]
        name=base["meta"]["collection"]
        meta={k:base["meta"][k] for k in ("pilot_sha256","manifest_sha256","versions","embedding","reranker")}
        meta.update(stats, size=size,utc=datetime.now(timezone.utc).isoformat(),
                    corpus_hash=digest(json.dumps(corpus,sort_keys=True).encode()))
        if size:
            assert stats["max_tokens"]<=size and stats["over_512"]==0
            name=f"eval_recursive_{size}"
            if client.collection_exists(name):
                name+="_"+uuid4().hex[:10]
            print("Embedding",name,stats,flush=True)
            vectors,meta["passage_embedding_ms"]=timed(embed,corpus)
            _,meta["index_ms"]=timed(index,client,name,corpus,vectors)
            meta.update(split_ms=split_ms,overlap=size//8)
            del vectors
        assert client.count(name,exact=True).count==len(corpus)
        meta["collection"]=name
        print("Querying",name,flush=True)
        question("Warm up document retrieval",client,name,ranker,corpus)
        queries=[dict(id=s["id"],**question(s["question"],client,name,ranker,corpus)) for s in samples]
        if not size:
            meta["baseline_positions_matched"]=all(x["vector_ids"]==y["vector_ids"] and
                x["reranked_ids"][:5]==y["reranked_ids"] for x,y in zip(queries,base["queries"],strict=True))
        path.write_bytes((json.dumps(dict(meta=meta,queries=queries),indent=2)+"\n").encode())
        print("Saved",name,flush=True)
    client.close()


if __name__=="__main__":
    main()
