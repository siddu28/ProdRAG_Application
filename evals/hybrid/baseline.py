"""Phase 1. Run from the project root with python -m evals.hybrid.baseline."""
import csv
import json
import logging
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path
from statistics import mean

from evals.development.run import DEV, inputs, verify_collection, make, digest
from evals.chunking.run import QdrantClient, settings, question, _get_ranker
from evals.baseline.score import distribution, judgments, metrics
from evals.retrieval.run import OUT as PRIOR

OUT = Path(__file__).parent / "results"
STAGES = {"dense": "vector_ids", "flashrank": "reranked_ids"}


def evaluate(samples, rows, corpus, texts):
    details, summary = [], {}
    for s, row in zip(samples, rows, strict=True):
        assert s["id"] == row["id"]
        spans, overlap, weights = judgments(s, corpus, texts)
        relevant = {i for i, weight in weights.items() if weight >= .20}
        assert bool(spans) == bool(relevant) == s["answerable"]
        row["relevant_ids"] = sorted(relevant)
        for stage, key in STAGES.items():
            for k in (5, 10, 30):
                values = metrics(row[key][:k], spans, overlap, relevant) if relevant else {}
                details.append(dict(id=s["id"], category=s["category"], question=s["question"],
                                    stage=stage, k=k, answerable=s["answerable"], **values))
    for stage in STAGES:
        summary[stage] = {}
        for k in (5, 10, 30):
            valid = [d for d in details if d["stage"] == stage and d["k"] == k and d["answerable"]]
            assert len(valid) == 63
            summary[stage][k] = {key: round(mean(d[key] for d in valid), 6)
                                 for key in ("recall", "precision", "mrr", "ndcg", "hit",
                                             "evidence_coverage", "complete")}
    assert summary["dense"][30]["recall"] == summary["flashrank"][30]["recall"]
    return details, summary


def main():
    logging.getLogger("httpx").setLevel(logging.WARNING)
    tok, samples, data = inputs()
    corpus, stats = make(256, tok, data, 32)
    previous = json.loads((PRIOR / "run.json").read_bytes())
    meta = previous["meta"]
    control = previous["runs"]["256/32-30"]
    assert digest(DEV.read_bytes()) == meta["development_sha256"]
    assert digest(json.dumps(corpus, sort_keys=True).encode()) == control["corpus_hash"]
    assert all(version(pkg) == v for pkg, v in meta["versions"].items())
    assert settings.LOCAL_RAG and settings.QDRANT_URL == "http://127.0.0.1:6333"
    name = control["collection"]
    client = QdrantClient(url=settings.QDRANT_URL, timeout=60)
    try:
        verify_collection(client, name, corpus)
        ranker = _get_ranker()
        assert Path(ranker.model_dir).name == meta["reranker"]
        print("Verified", name, len(corpus), "chunks", flush=True)
        def run(q):
            return question(q, client, name, ranker, corpus, 30)
        run("Warm up document retrieval")
        rows = []
        for s in samples:
            row = run(s["question"])
            row["dense_ms"] = round(row["embed_ms"] + row["search_ms"], 3)
            rows.append(dict(id=s["id"], **row))
            if len(rows) % 10 == 0:
                print(len(rows), "/ 70", flush=True)
    finally:
        client.close()
    details, summary = evaluate(samples, rows, corpus, data[1])
    assert [r["id"] for r in rows] == [r["id"] for r in control["queries"]]
    matches = {k: sum(a[k][:10] == b[k][:10] for a, b in zip(rows, control["queries"]))
               for k in STAGES.values()}
    timing = {k: distribution([r[k] for r in rows]) for k in rows[0] if k.endswith("_ms")}
    info = dict(utc=datetime.now(timezone.utc).isoformat(), collection=name, chunks=stats["chunks"],
                corpus_hash=control["corpus_hash"], previous_top10_matches=matches,
                development=70, answerable=63, size=256, overlap=32, candidates=30,
                **{k: meta[k] for k in ("embedding", "reranker", "versions", "development_sha256", "manifest_sha256")})
    OUT.mkdir(exist_ok=True)
    for filename, content in [("rankings", rows), ("summary", dict(meta=info, timing=timing, scores=summary))]:
        (OUT / (filename + ".json")).write_text(json.dumps(content, indent=2) + "\n", encoding="utf8")
    with (OUT / "questions.csv").open("w", newline="", encoding="utf8") as f:
        writer = csv.DictWriter(f, fieldnames=list(next(d for d in details if d["answerable"])), lineterminator="\n")
        writer.writeheader()
        writer.writerows(details)
    print(timing, matches)


if __name__ == "__main__":
    main()
