"""Phase 2: build or verify an isolated Qdrant dense + BM25 evaluation collection."""
from datetime import datetime, timezone
from importlib.metadata import version
import json
import logging
from pathlib import Path
from statistics import mean

import numpy as np
from fastembed.sparse.bm25 import Bm25
from fastembed.common.utils import remove_non_alphanumeric
from qdrant_client import models

from evals.hybrid.baseline import OUT, DEV, digest, inputs, make, settings, QdrantClient, verify_collection
from evals.chunking.run import embed_query

TARGET = "eval_hybrid_256_32_bm25_v1"
STOP = Path("storage/models/bm25/english.txt")
SHA = "019f104ba2ed07436d05f9cdd3383034ad66014edc27fc651f837e1a038b6451"


def bm25(avg_len=256.0):
    if digest(STOP.read_bytes()) != SHA:
        raise ValueError("Unexpected Qdrant/bm25 English stopword file")
    return Bm25("Qdrant/bm25", language="english", avg_len=avg_len, k=1.2, b=0.75,
                specific_model_path=str(STOP.parent), local_files_only=True)


def sparse(embedding):
    pairs = sorted(zip(embedding.indices.tolist(), embedding.values.tolist(), strict=True))
    return models.SparseVector(indices=[i for i, _ in pairs], values=[v for _, v in pairs])


def read_points(client, name):
    cursor, points = None, {}
    while True:
        batch, cursor = client.scroll(name, limit=64, offset=cursor, with_payload=True, with_vectors=True)
        points.update((p.id, p) for p in batch)
        if cursor is None:
            return points


def verify(client, points):
    config = client.get_collection(TARGET).config.params
    assert config.vectors["dense"].size == 384
    assert config.vectors["dense"].distance == models.Distance.COSINE
    assert config.sparse_vectors["bm25"].modifier == models.Modifier.IDF
    stored = read_points(client, TARGET)
    assert set(stored) == {p.id for p in points}
    for expected in points:
        actual = stored[expected.id]
        assert actual.payload == expected.payload
        assert set(actual.vector) == {"dense", "bm25"}
        np.testing.assert_allclose(actual.vector["dense"], expected.vector["dense"], atol=1e-6)
        a, b = actual.vector["bm25"], expected.vector["bm25"]
        assert a.indices == b.indices and len(a.indices) == len(set(a.indices))
        np.testing.assert_allclose(a.values, b.values, rtol=1e-6)


def smoke(client, source, model):
    checks = []
    for query in ("Kubernetes autoscaling", "NUMA", "LaTeX"):
        vector = embed_query(query)
        terms = sparse(next(model.query_embed(query)))
        def search(name, q, using=None, prefetch=None):
            hits = client.query_points(collection_name=name, query=q, using=using, limit=10,
                                       prefetch=prefetch, with_payload=False).points
            assert hits and all(np.isfinite(p.score) for p in hits)
            return [p.id for p in hits]
        dense = search(TARGET, vector, "dense")
        assert dense == search(source, vector)
        lexical = search(TARGET, terms, "bm25")
        fused = search(TARGET, models.FusionQuery(fusion=models.Fusion.RRF), prefetch=[
            models.Prefetch(query=vector, using="dense", limit=10),
            models.Prefetch(query=terms, using="bm25", limit=10)])
        assert len(fused) == len(set(fused)) == 10 and set(fused) <= set(dense + lexical)
        checks.append(dict(query=query, dense=dense, sparse=lexical, rrf=fused))
    return checks


def main():
    logging.getLogger("httpx").setLevel(logging.WARNING)
    if not __debug__ or settings.QDRANT_URL != "http://127.0.0.1:6333" or not settings.LOCAL_RAG:
        raise RuntimeError("Use the local evaluation environment with assertions enabled")
    meta = json.loads((OUT / "summary.json").read_bytes())["meta"]
    source = meta["collection"]
    assert source == "eval_recursive_256" and TARGET != settings.QDRANT_COLLECTION
    assert all(version(k) == v for k, v in meta["versions"].items())
    tok, _, data = inputs()
    corpus, _ = make(256, tok, data, 32)
    assert digest(DEV.read_bytes()) == meta["development_sha256"]
    assert digest(json.dumps(corpus, sort_keys=True).encode()) == meta["corpus_hash"]
    assert len(corpus) == meta["chunks"] == 348
    client = QdrantClient(url=settings.QDRANT_URL, timeout=60)
    try:
        verify_collection(client, source, corpus)
        old = read_points(client, source)
        assert set(old) == set(corpus)
        docs = [corpus[i]["text"] for i in range(len(corpus))]
        model = bm25()
        # Match the length used by FastEmbed's term-frequency denominator.
        avg = mean(len(model._stem(model.tokenizer.tokenize(remove_non_alphanumeric(t)))) for t in docs)
        model.avg_len = avg
        vectors = [sparse(v) for v in model.embed(docs)]
        points = []
        for i, v in enumerate(vectors):
            assert old[i].payload == corpus[i] and len(old[i].vector) == 384
            assert np.isfinite(old[i].vector).all() and abs(np.linalg.norm(old[i].vector)-1) < 1e-5
            assert v.indices and np.isfinite(v.values).all() and min(v.values) > 0, i
            points.append(models.PointStruct(id=i, payload=corpus[i], vector={"dense":old[i].vector, "bm25":v}))
        assert len(points) == len(corpus)
        print("Prepared", len(points), "points, mean BM25 length", avg, flush=True)
        if not client.collection_exists(TARGET):
            if not client.create_collection(TARGET,
                    vectors_config={"dense": models.VectorParams(size=384, distance=models.Distance.COSINE)},
                    sparse_vectors_config={"bm25": models.SparseVectorParams(modifier=models.Modifier.IDF)}):
                raise RuntimeError("Collection creation failed")
            for j in range(0, len(points), 64):
                client.upsert(TARGET, points[j:j+64], wait=True)
        else:
            print("Existing collection: verification only")
        verify(client, points)
        probes = smoke(client, source, model)
        counts = [len(v.indices) for v in vectors]
        report = dict(verified_utc=datetime.now(timezone.utc).isoformat(), source=source, collection=TARGET,
                      documents=len(data[0]), chunks=len(points), corpus_hash=meta["corpus_hash"],
                      size=256, overlap=32, dense=meta["embedding"], dimension=384, distance="Cosine",
                      versions=meta["versions"], server=client.info().version,
                      bm25=dict(model="Qdrant/bm25", language="english", stopwords_sha256=SHA,
                                k=model.k, b=model.b, avg_len=avg, modifier="idf",
                                nonzero_terms=dict(min=min(counts), max=max(counts), total=sum(counts))),
                      verified_payloads_and_vectors=len(points), probes=probes)
        (OUT / "index.json").write_text(json.dumps(report, indent=2)+"\n", encoding="utf8")
        print("Verified", TARGET, report["bm25"], len(probes), "probes")
    finally:
        client.close()


if __name__ == "__main__":
    main()
