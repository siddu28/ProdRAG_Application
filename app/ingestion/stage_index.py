"""Rebuild the live local library into a fresh token index without changing routing."""
from collections import Counter, defaultdict
from pathlib import Path
import json

from qdrant_client import models

from app.config import settings
from app.ingestion.processor import process_file, qdrant_client as client

LEGACY = "enterprise_rag_local"


def inventory(collection):
    docs = defaultdict(Counter)
    offset = None
    while True:
        points, offset = client.scroll(collection, limit=256, offset=offset, with_vectors=False)
        for point in points:
            p = point.payload
            docs[p["source_type"], p["source"], p.get("workspace")][p["text"]] += 1
        if offset is None:
            return docs


def build():
    if settings.HYBRID:
        raise RuntimeError("Use app.ingestion.stage_hybrid for the hybrid collection")
    target = settings.QDRANT_COLLECTION
    if not settings.TOKEN_INDEX or target == LEGACY or client.collection_exists(target):
        raise RuntimeError("Select bge256_v1 and a fresh destination. Existing collections are protected.")
    before = inventory(LEGACY)
    if not before:
        raise RuntimeError("Empty source")
    raw = Path("storage/raw").resolve()
    for (folder, name, owner), chunks in before.items():
        path = (raw / folder / name).resolve()
        path.relative_to(raw)
        if not path.is_file() or (folder.startswith("uploads/") and
                                  (not owner or folder.split("/")[1] != owner)):
            raise ValueError("Missing original or invalid upload owner")
        old = Path("storage/processed", folder, name + ".json")
        if Counter(json.loads(old.read_text(encoding="utf-8"))["chunks"]) != chunks:
            raise ValueError("Legacy chunks differ from local metadata")
    client.create_collection(target, vectors_config=models.VectorParams(
        size=settings.VECTOR_SIZE, distance=models.Distance.COSINE))
    expected = {}
    for key in before:
        folder, name, owner = key
        count = process_file(str(raw / folder / name), name, folder, workspace=owner)
        if not count:
            raise RuntimeError("Empty document")
        output = Path("storage/processed", settings.PROFILE, folder, name + ".json")
        expected[key] = Counter(json.loads(output.read_text(encoding="utf-8"))["chunks"])
        print(name, count, flush=True)
    if inventory(target) != expected or inventory(LEGACY) != before:
        raise RuntimeError("Collection verification failed. Keep the legacy profile.")
    print("Verified", len(before), "documents,", client.count(target, exact=True).count, "points")


if __name__ == "__main__":
    from app.tracing import configure
    configure("enterprise-ingestion")
    try:
        build()
    finally:
        from app.guardrails.frameworks import shutdown
        shutdown()
