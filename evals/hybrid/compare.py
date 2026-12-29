"""Phase 3 paired comparison. Run python -m evals.hybrid.compare from the root."""
from contextlib import closing
import csv
import json
import logging
from datetime import datetime, timezone
from importlib.metadata import version
from statistics import mean
from time import perf_counter

from flashrank import RerankRequest
from qdrant_client import models

from evals.hybrid.index import TARGET, bm25, sparse, read_points, embed_query
from evals.hybrid.baseline import (OUT, DEV, inputs, make, digest, settings, QdrantClient,
                                   _get_ranker, judgments, metrics, distribution)

NAMES = dict(A="Dense", B="BM25", C="RRF", D="RRF + FlashRank", E="Dense + FlashRank")
DEPTH = 30


def retrieve(branch, query, client, ranker, model, corpus):
    start = perf_counter()
    if branch != "B":
        dense = embed_query(query)
    if branch != "A":
        terms = sparse(next(model.query_embed(query)))
    args = dict(collection_name=TARGET, limit=DEPTH, with_payload=True,
                query_filter=models.Filter(should=[
                    models.IsEmptyCondition(is_empty=models.PayloadField(key="workspace"))]))
    if branch == "A":
        args.update(query=dense, using="dense")
    elif branch == "B":
        args.update(query=terms, using="bm25")
    else:
        args.update(query=models.FusionQuery(fusion=models.Fusion.RRF), prefetch=[
            models.Prefetch(query=dense, using="dense", limit=DEPTH),
            models.Prefetch(query=terms, using="bm25", limit=DEPTH)])
    points = client.query_points(**args).points if branch != "B" or terms.indices else []
    elapsed = round(1000*(perf_counter()-start), 3)
    ids = [p.id for p in points]
    out = {branch: dict(ids=ids, ms=elapsed, scores=[p.score for p in points])}
    if branch != "B":
        docs = [dict(id=p.id, text=p.payload["source"]+"\n"+p.payload["text"]) for p in points]
        ranks = ranker.rerank(RerankRequest(query=query, passages=docs))
        total = round(1000*(perf_counter()-start), 3)
        order = [r["id"] for r in ranks]
        assert len(ids) == DEPTH and sorted(ids) == sorted(order)
        out["E" if branch == "A" else "D"] = dict(ids=order, ms=total,
                                                   scores=[float(r["score"]) for r in ranks])
    assert len(set(ids)) == len(ids) and all(p.payload == corpus[p.id] for p in points)
    return out


def score(samples, rows, corpus, texts):
    details, summary = [], {}
    for s, row in zip(samples, rows, strict=True):
        spans, overlap, weights = judgments(s, corpus, texts)
        relevant = {i for i, w in weights.items() if w >= .20}
        assert s["id"] == row["id"] and bool(relevant) == s["answerable"]
        assert sorted(relevant) == row["relevant_ids"]
        for stage in NAMES:
            run = row[stage]
            for k in (5, 10, 30):
                top = run["ids"][:k]
                # Missing BM25 slots count as nonrelevant. Corpus IDs are nonnegative.
                padded = top + list(range(len(top)-k, 0))
                values = metrics(padded, spans, overlap, relevant) if relevant else {}
                details.append(dict(id=s["id"], question=s["question"], answerable=s["answerable"],
                                    category=s["category"], stage=stage, k=k, returned=len(top),
                                    ms=run["ms"], **values))
    for stage, label in NAMES.items():
        result = dict(label=label, timing_ms=distribution([r[stage]["ms"] for r in rows]))
        for k in (5, 10, 30):
            valid = [d for d in details if d["stage"] == stage and d["k"] == k and d["answerable"]]
            assert len(valid) == 63
            result[str(k)] = {key: round(mean(d[key] for d in valid), 6)
                              for key in ("recall","precision","mrr","ndcg","hit","evidence_coverage","complete")}
            result[str(k)]["misses"] = [d["id"] for d in valid if not d["hit"]]
        summary[stage] = result
    return details, summary


def main():
    if not __debug__ or not settings.LOCAL_RAG or settings.QDRANT_URL != "http://127.0.0.1:6333":
        raise RuntimeError("Run with assertions enabled against local Qdrant")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    tok, samples, data = inputs()
    corpus, _ = make(256, tok, data, 32)
    baseline = json.loads((OUT/"summary.json").read_bytes())
    prior = json.loads((OUT/"rankings.json").read_bytes())
    index = json.loads((OUT/"index.json").read_bytes())
    assert index["collection"] == TARGET
    assert digest(DEV.read_bytes()) == baseline["meta"]["development_sha256"]
    assert digest(json.dumps(corpus, sort_keys=True).encode()) == index["corpus_hash"] == baseline["meta"]["corpus_hash"]
    assert all(version(k) == v for k,v in index["versions"].items())
    model = bm25(index["bm25"]["avg_len"])
    ranker = _get_ranker()
    rows = []
    with closing(QdrantClient(url=settings.QDRANT_URL, timeout=60)) as client:
        assert client.info().version == index["server"]
        points = read_points(client, TARGET)
        assert {i:p.payload for i,p in points.items()} == corpus
        assert all(set(p.vector) == {"dense","bm25"} for p in points.values())
        for branch in "ABC":
            retrieve(branch, "Warm up document retrieval", client, ranker, model, corpus)
        for n, (s, old) in enumerate(zip(samples, prior, strict=True)):
            assert s["id"] == old["id"]
            row = dict(id=s["id"], relevant_ids=old["relevant_ids"])
            for branch in ("ABC","BCA","CAB")[n%3]:
                row.update(retrieve(branch, s["question"], client, ranker, model, corpus))
            assert set(row["C"]["ids"]) <= set(row["A"]["ids"] + row["B"]["ids"])
            rows.append(row)
            if len(rows)%10 == 0:
                print(len(rows), "/ 70", flush=True)
    (OUT/"comparison_rankings.json").write_text(json.dumps(rows, indent=1)+"\n", encoding="utf8")
    details, summary = score(samples, rows, corpus, data[1])
    parity = {stage:sum(r[stage]["ids"][:10] == p[key][:10] for r,p in zip(rows,prior))
              for stage,key in [("A","vector_ids"),("E","reranked_ids")]}
    meta = dict(utc=datetime.now(timezone.utc).isoformat(), collection=TARGET, depth=DEPTH,
                rrf="Qdrant native default", server=index["server"], dense_top10_matches=parity,
                development_sha256=baseline["meta"]["development_sha256"], corpus_hash=index["corpus_hash"])
    (OUT/"comparison.json").write_text(json.dumps(dict(meta=meta, results=summary), indent=2)+"\n", encoding="utf8")
    with (OUT/"comparison.csv").open("w", newline="", encoding="utf8") as f:
        writer = csv.DictWriter(f, fieldnames=list(next(d for d in details if d["answerable"])), lineterminator="\n")
        writer.writeheader()
        writer.writerows(details)
    print(parity)
    for stage,result in summary.items():
        print(stage, result["10"], result["timing_ms"])


if __name__ == "__main__":
    main()
