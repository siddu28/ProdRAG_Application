"""Development-only ablation of deterministic expansion on standalone questions."""
import csv
from pathlib import Path
from statistics import mean
from evals.retrieval.run import load_inputs, verify_collection, question, QdrantClient, settings, _get_ranker
from evals.chunking.score import bounded, judgments, metrics, pack
from app.agents import intent
from app.agents.query_transform import expand


def main():
    tok, samples, data, prior, corpora = load_inputs()
    label = "256/32"
    corpus = corpora[label]
    name = prior["runs"][label]["collection"]
    assert name == "eval_recursive_256" and settings.QDRANT_URL == "http://127.0.0.1:6333"
    client = QdrantClient(url=settings.QDRANT_URL)
    verify_collection(client, name, corpus)
    ranker = _get_ranker()
    rows = []
    for s in samples:
        q = s["question"]
        if intent.classify(q) != "direct" or expand(q) == q:
            continue
        spans, overlap, weights = judgments(s, corpus, data[1])
        for variant, query in [("original", q), ("expanded", expand(q))]:
            result = question(query, client, name, ranker, corpus, 30)
            ids = result["reranked_ids"][:10]
            tokens, ends = pack(tok, corpus, ids, 2400)
            row = dict(id=s["id"], variant=variant, tokens=tokens, retrieval_ms=result["total_ms"])
            if spans:
                positive = {k for k,v in weights.items() if v >= .2}
                row.update(metrics(ids, spans, overlap, positive))
                row.update(bounded(spans, overlap, ends))
            rows.append(row)
    for variant in ("original","expanded"):
        group = [r for r in rows if r["variant"]==variant and "coverage" in r]
        print(variant, len(group), {m:round(mean(r[m] for r in group),4)
                                    for m in ("coverage","complete","mrr","recall","precision")})
    with Path(__file__).with_name("expansion.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f,fieldnames=list(dict.fromkeys(k for r in rows for k in r)))
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    main()
