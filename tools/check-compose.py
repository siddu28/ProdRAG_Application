"""Pipe to the running API's Python interpreter. Uses no accounts or LLM calls."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx

from app.config import settings
from app.ingestion.file_security import extract


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


require(os.geteuid() != 0, "API should not run as root")
require(settings.HYBRID and settings.TOKEN_INDEX and settings.RERANK_MODE == "off",
        "Unexpected retrieval profile")
with httpx.Client(trust_env=False, timeout=15) as client:
    ready = client.get("http://127.0.0.1:8000/health/ready").raise_for_status().json()
    require(ready["status"] == "ready" and not ready["registration"], "Check readiness and registration")
    require(client.get("http://127.0.0.1:8000/conversations").status_code == 401,
            "Conversation access should require a session")
    info = client.get(settings.QDRANT_URL + "/collections/" + settings.HYBRID_COLLECTION)
    params = info.raise_for_status().json()["result"]["config"]["params"]
    require(params["vectors"]["dense"]["size"] == 384 and
            params["sparse_vectors"]["bm25"]["modifier"] == "idf", "Hybrid schema mismatch")
print("Readiness, anonymous access and hybrid index checks passed.")
with TemporaryDirectory(dir="storage") as folder:
    sample = Path(folder) / "smoke.txt"
    sample.write_text("Synaptra document check.", encoding="utf8")
    require(extract(sample, sample.name) == "Synaptra document check.", "Parser mismatch")
print("Storage, antivirus and protected parser checks passed.")
