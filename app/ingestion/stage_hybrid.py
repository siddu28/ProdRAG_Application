"""Copy and verify the local 256/32 library. Never overwrite an existing collection."""
from collections import Counter

import numpy as np
from qdrant_client import models

from app.config import settings
from app.services.retrieval.hybrid import named_points, validate_index
from app.services.retrieval.qdrant_service import client


def read(name):
    items, offset = {}, None
    while True:
        points, offset = client.scroll(name, limit=64, offset=offset, with_payload=True, with_vectors=True)
        items.update((p.id, p) for p in points)
        if offset is None:
            return items


def build():
    source, target = settings.DENSE_COLLECTION, settings.HYBRID_COLLECTION
    if not settings.TOKEN_INDEX or settings.QDRANT_URL != "http://127.0.0.1:6333" or source == target:
        raise RuntimeError("Select the local bge256_v1 profile")
    originals = read(source)
    if not originals:
        raise RuntimeError("Empty dense library")
    docs = Counter()
    for p in originals.values():
        folder, owner = p.payload["source_type"], p.payload.get("workspace")
        if folder.startswith("uploads/") and (not owner or folder.split("/")[1] != owner):
            raise ValueError("Invalid private document owner")
        docs[owner, folder, p.payload["source"]] += 1
    converted = named_points(list(originals.values()))
    if not client.collection_exists(target):
        if not client.create_collection(target,
                vectors_config={"dense":models.VectorParams(size=384, distance=models.Distance.COSINE)},
                sparse_vectors_config={"bm25":models.SparseVectorParams(modifier=models.Modifier.IDF)}):
            raise RuntimeError("Could not create collection")
        for i in range(0,len(converted),64):
            client.upsert(target, points=converted[i:i+64], wait=True)
    validate_index(client)
    stored = read(target)
    if stored.keys() != originals.keys():
        raise RuntimeError("Different ID sets. Reconcile indexes before switching retrieval.")
    for point in converted:
        found = stored[point.id]
        if found.payload != point.payload or set(found.vector) != {"dense","bm25"}:
            raise ValueError("Payload or vector mismatch")
        np.testing.assert_allclose(found.vector["dense"], point.vector["dense"], atol=1e-6)
        a, b = found.vector["bm25"], point.vector["bm25"]
        if a.indices != b.indices:
            raise ValueError("BM25 token mismatch")
        np.testing.assert_allclose(a.values, b.values, rtol=1e-6)
    if read(source) != originals:
        raise RuntimeError("Source changed while staging")
    print("Verified",len(docs),"documents,",len(stored),"chunks,",
          sum(count for (owner,_,_),count in docs.items() if owner),"private chunks")


if __name__ == "__main__":
    build()
