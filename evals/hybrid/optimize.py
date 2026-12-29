"""Phase 4. Read-only development sweep. Stage 1 collects top 50 once per branch."""
import json
import re
from itertools import product
from statistics import mean
from time import perf_counter
from contextlib import closing

from evals.hybrid.compare import (OUT, TARGET, DEV, settings, inputs, make, digest, bm25, sparse,
                                  read_points, models, embed_query, QdrantClient, judgments, metrics)

DEPTHS = (20, 30, 50)
CONSTANTS = (10, 30, 60)


def fuse(row, dense, lexical, constant):
    scores = {}
    for ids in (row["dense"][:dense], row["bm25"][:lexical]):
        for rank, i in enumerate(ids, 1):
            scores[i] = scores.get(i, 0) + 1 / (constant + rank)
    return sorted(scores, key=lambda i: (-scores[i], i))


def summarize(records):
    out = {}
    for group in ("all", "identifier", "paraphrase"):
        subset = [r for r in records if group == "all" or r[group]]
        out[group] = dict(n=len(subset), **{k: mean(r[k] for r in subset) for k in
                          ("recall5","precision5","recall","precision","mrr","ndcg","evidence_coverage","hit")})
    return out


def measure(sample, order, labels):
    spans, overlap, relevant = labels
    top = order[:10] + list(range(min(0, len(order)-10), 0))
    five = metrics(top[:5], spans, overlap, relevant)
    return dict(id=sample["id"], recall5=five["recall"], precision5=five["precision"],
                paraphrase=sample["category"] == "paraphrase",
                identifier=bool(re.search(r"\b[A-Z]{2,}|\b\w*\d\w*|[a-z][A-Z]|[a-zA-Z][./_-]\w", sample["question"])),
                **metrics(top, spans, overlap, relevant))


def dataset():
    tok, samples, data = inputs()
    corpus, _ = make(256, tok, data, 32)
    meta = json.loads((OUT/"comparison.json").read_bytes())["meta"]
    assert digest(DEV.read_bytes()) == meta["development_sha256"]
    assert digest(json.dumps(corpus, sort_keys=True).encode()) == meta["corpus_hash"]
    labels = {}
    for s in samples:
        if s["answerable"]:
            spans, overlap, weights = judgments(s, corpus, data[1])
            labels[s["id"]] = (spans, overlap, {i for i,w in weights.items() if w >= .2})
    return samples, corpus, labels


def main():
    assert __debug__ and settings.LOCAL_RAG and settings.QDRANT_URL == "http://127.0.0.1:6333"
    samples, corpus, labels = dataset()
    model = bm25()
    rows = []
    with closing(QdrantClient(url=settings.QDRANT_URL, timeout=60)) as client:
        assert {i:p.payload for i,p in read_points(client,TARGET).items()} == corpus
        def query(q):
            start = perf_counter()
            vectors = [embed_query(q), sparse(next(model.query_embed(q)))]
            searches = [models.QueryRequest(query=v, using=key, limit=50, with_payload=True)
                        for key,v in zip(("dense","bm25"), vectors)]
            results = client.query_batch_points(collection_name=TARGET, requests=searches)
            elapsed = (perf_counter()-start)*1000
            dense, lexical = [[p.id for p in r.points] for r in results]
            assert len(set(dense)) == 50 and len(set(lexical)) == len(lexical)
            return dict(dense=dense, bm25=lexical, search_ms=elapsed)
        query("Warm up document retrieval")
        for s in samples:
            rows.append(dict(id=s["id"], **query(s["question"])))
    experiments = []
    for args in product(DEPTHS, DEPTHS, CONSTANTS):
        records = [measure(s, fuse(r,*args), labels[s["id"]]) for s,r in zip(samples,rows)
                   if s["answerable"]]
        experiments.append(dict(args=args, **summarize(records)))
    # Prefer complete evidence within ten, then early ranking. Favor smaller pools on ties.
    experiments.sort(key=lambda x: (-x["all"]["evidence_coverage"], -x["all"]["ndcg"],
                                     -x["all"]["recall5"], sum(x["args"][:2])))
    best = experiments[0]["args"]
    for r in rows:
        r["order"] = fuse(r,*best)[:50]
        r["disagree"] = r["dense"][:1] != r["bm25"][:1]
    (OUT/"sweep.json").write_text(json.dumps(dict(grid=experiments,rows=rows),indent=1)+"\n")
    print(best, experiments[0]["all"], sum(r["disagree"] for r in rows))


if __name__ == "__main__":
    main()
