"""Run from project root with python -m evals.baseline.run. No chat API calls."""
import os
os.environ.update(LOCAL_RAG="true", LOGFIRE_IGNORE_NO_CONFIG="1")
from importlib.metadata import version
import json
from pathlib import Path
from time import perf_counter
from datetime import datetime, timezone
from uuid import uuid4

from flashrank import RerankRequest
from qdrant_client import QdrantClient, models
from tokenizers import Tokenizer

from evals.golden.build import HERE, ROOT, digest, read_corpus
from app.config import settings
from app.services.retrieval.embedding import get_embedding_model, embed_query, embed_texts
from app.services.retrieval.ranking_service import _get_ranker

OUT = Path(__file__).resolve().parent / "results"
PILOT = HERE / "pilot.jsonl"


def timed(fn, *args, **kwargs):
    start = perf_counter()
    value = fn(*args, **kwargs)
    return value, round(1000*(perf_counter()-start), 3)


def passages(docs, texts, chunks):
    return {i: dict(document=name, start=a, end=b, source=Path(docs[name]["path"]).name,
                    text=texts[name][a:b])
            for i, (name,a,b) in enumerate((name,a,b) for name,ranges in chunks.items() for a,b in ranges)}


def index(client, name, corpus, vectors):
    # Create only a fresh collection. Never delete or replace existing collections.
    client.create_collection(name, vectors_config=models.VectorParams(size=384, distance=models.Distance.COSINE))
    points = [models.PointStruct(id=i, vector=vectors[i], payload=p) for i,p in corpus.items()]
    for i in range(0,len(points),64):
        client.upsert(collection_name=name, points=points[i:i+64], wait=True)
    assert client.count(name, exact=True).count == len(points)


def main():
    if Path.cwd().resolve() != ROOT:
        raise SystemExit("Run from the project root")
    if (OUT/"run.json").exists():
        raise SystemExit("Baseline already saved. Archive the results directory before another run.")
    docs,texts,chunks = read_corpus()
    corpus = passages(docs,texts,chunks)
    samples = [json.loads(line) for line in PILOT.read_bytes().splitlines()]
    assert len(corpus)==330 and len(samples)==20 and all(s["pilot"] and s["split"]=="development" for s in samples)
    assert len({(p["source"], p["text"]) for p in corpus.values()})==len(corpus)
    assert settings.QDRANT_URL == "http://127.0.0.1:6333"
    client = QdrantClient(url=settings.QDRANT_URL, timeout=30)
    name = "eval_baseline"
    if client.collection_exists(name):
        name += "_" + uuid4().hex[:10]
    meta = dict(collection=name, utc=datetime.now(timezone.utc).isoformat(),
                pilot_sha256=digest(PILOT.read_bytes()), manifest_sha256=digest((HERE/"manifest.json").read_bytes()),
                versions={k:version(k) for k in ("fastembed","flashrank","qdrant-client","langchain-text-splitters","tokenizers")})
    tok_path = ROOT/"storage/models/bge/tokenizer.json"
    assert digest(tok_path.read_bytes()) == json.loads((HERE/"manifest.json").read_bytes())["tokenizer_sha256"]
    tok = Tokenizer.from_file(str(tok_path))
    tok.no_truncation()
    tok.no_padding()
    _,meta["embedding_init_ms"] = timed(get_embedding_model)
    ranker,meta["ranker_init_ms"] = timed(_get_ranker)
    meta["reranker"] = Path(ranker.model_dir).name
    meta["embedding"] = "BAAI/bge-small-en-v1.5"
    meta["chunks"] = len(corpus)
    meta["over_512"] = sum(len(tok.encode(p["text"]).ids)>512 for p in corpus.values())
    print("Embedding",len(corpus),"chunks",flush=True)
    vectors,meta["passage_embedding_ms"] = timed(embed_texts,[p["text"] for p in corpus.values()])
    assert len(vectors)==len(corpus) and all(len(v)==384 for v in vectors)
    _,meta["index_ms"] = timed(index,client,name,corpus,vectors)
    print("Indexed",name,flush=True)
    filters = models.Filter(should=[models.IsEmptyCondition(is_empty=models.PayloadField(key="workspace"))])

    def run(q):
        start = perf_counter()
        vector,embed_ms = timed(embed_query,q)
        response,search_ms = timed(client.query_points, collection_name=name, query=vector, limit=15,
                                   query_filter=filters, with_payload=True)
        ids = [p.id for p in response.points]
        assert len(set(ids))==15
        docs = [dict(id=p.id,text=p.payload["source"]+"\n"+p.payload["text"]) for p in response.points]
        # Same input as search_and_rank. Use the ranker directly so a failure cannot silently return vector order.
        ranked,rank_ms = timed(ranker.rerank,RerankRequest(query=q,passages=docs))
        end_ms = round((perf_counter()-start)*1000,3)
        order = [r["id"] for r in ranked[:5]]
        assert len(set(order))==5 and set(order)<=set(ids)
        assert all(p.payload==corpus[p.id] for p in response.points)
        def size(top):
            text = "\n\n".join("CONTENT: "+corpus[i]["source"]+"\n"+corpus[i]["text"] for i in top)+"\n\n"
            return len(tok.encode(text, add_special_tokens=False).ids)
        return dict(vector_ids=ids,cosine=[float(p.score) for p in response.points],
                    reranked_ids=order,rerank_scores=[float(r["score"]) for r in ranked[:5]],
                    embed_ms=embed_ms,search_ms=search_ms,rerank_ms=rank_ms,total_ms=end_ms,
                    vector5_tokens=size(ids[:5]),reranked5_tokens=size(order))

    run("Warm up document retrieval")
    rows = []
    for s in samples:
        row = dict(id=s["id"],**run(s["question"]))
        print(s["id"],row["total_ms"],flush=True)
        rows.append(row)
    client.close()
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT/"run.json").write_bytes((json.dumps(dict(meta=meta,queries=rows),indent=2)+"\n").encode())
    print(meta)


if __name__ == "__main__":
    main()
