"""Local named-vector schema. Keep BM25 settings stable across all upload batches."""
from functools import lru_cache
from hashlib import sha256
from pathlib import Path

import logfire
from qdrant_client import models

from app.config import settings

STOPWORDS = Path("storage/models/bm25/english.txt")
STOP_HASH = "019f104ba2ed07436d05f9cdd3383034ad66014edc27fc651f837e1a038b6451"


@lru_cache(maxsize=1)
def encoder():
    from fastembed.sparse.bm25 import Bm25
    if sha256(STOPWORDS.read_bytes()).hexdigest() != STOP_HASH:
        raise ValueError("Unexpected Qdrant/bm25 English stopwords")
    return Bm25("Qdrant/bm25", language="english", k=1.2, b=0.75, avg_len=84.27011494252874,
                specific_model_path=str(STOPWORDS.parent), local_files_only=True)


def sparse(vector):
    order = vector.indices.argsort()
    return models.SparseVector(indices=vector.indices[order].tolist(), values=vector.values[order].tolist())


def named_points(points):
    vectors = encoder().embed([p.payload["text"] for p in points])
    return [models.PointStruct(id=p.id, payload=p.payload, vector={"dense":p.vector, "bm25":sparse(v)})
            for p,v in zip(points, vectors, strict=True)]


def validate_index(client, *, initialize=False):
    encoder()
    # Only explicitly provision a new workspace. Never recreate a mismatched index.
    if initialize and not client.collection_exists(settings.HYBRID_COLLECTION):
        client.create_collection(
            settings.HYBRID_COLLECTION,
            vectors_config={"dense": models.VectorParams(size=settings.VECTOR_SIZE, distance=models.Distance.COSINE)},
            sparse_vectors_config={"bm25": models.SparseVectorParams(modifier=models.Modifier.IDF)},
        )
    info = client.get_collection(settings.HYBRID_COLLECTION)
    cfg = info.config.params
    if ((not initialize and not info.points_count) or cfg.vectors["dense"].size != settings.VECTOR_SIZE
            or cfg.vectors["dense"].distance != models.Distance.COSINE
            or cfg.sparse_vectors["bm25"].modifier != models.Modifier.IDF):
        raise RuntimeError("Invalid hybrid collection. Run python -m app.ingestion.stage_hybrid")


def search(client, query, vector, filters, limit, progress):
    """Qdrant applies visibility before each branch's cutoff and again after fusion."""
    if progress:
        progress("Encoding BM25 keywords")
    with logfire.span("Encode BM25 query") as span:
        terms = sparse(next(encoder().query_embed(query)))
        span.set_attribute("terms", len(terms.indices))
    common = dict(collection_name=settings.HYBRID_COLLECTION, query_filter=filters,
                  limit=limit, with_payload=True)
    if not terms.indices:
        if progress:
            progress("No searchable keywords. Using dense retrieval")
        with logfire.span("Dense search without BM25 terms"):
            return client.query_points(query=vector, using="dense", **common).points, True

    branches = [("dense",vector), ("bm25",terms)]
    prefetch = [models.Prefetch(query=v, using=name, limit=limit, filter=filters)
                for name,v in branches]
    if progress:
        progress("Searching Qdrant with dense vectors and BM25, then combining ranks with RRF")
    with logfire.span("Qdrant hybrid search and RRF", dense_limit=limit, bm25_limit=limit,
                      reranker=settings.RERANK_MODE) as span:
        points = client.query_points(prefetch=prefetch, query=models.FusionQuery(fusion=models.Fusion.RRF),
                                     **common).points
        span.set_attribute("fused_candidates", len(points))
    disagree = False
    if points and settings.RERANK_MODE == "selective":
        with logfire.span("Check dense and BM25 leaders") as span:
            leaders = client.query_batch_points(collection_name=settings.HYBRID_COLLECTION, requests=[
                models.QueryRequest(query=v, using=name, filter=filters, limit=1, with_payload=False)
                for name,v in branches])
            disagree = not all(x.points for x in leaders) or leaders[0].points[0].id != leaders[1].points[0].id
            span.set_attribute("disagree", disagree)
    return points, disagree
