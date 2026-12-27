"""Check saved rankings with the application's retrieval functions."""
import json
import logging
from unittest.mock import patch

from evals.development.run import ALL, OUT, inputs, make
from app.services.retrieval import qdrant_service as service
from app.services.retrieval.ranking_service import rerank_documents


def replay():
    logging.getLogger("httpx").setLevel(logging.WARNING)
    tok, samples, data = inputs()
    runs = json.loads((OUT / "run.json").read_bytes())["runs"]
    assert service.settings.QDRANT_URL == "http://127.0.0.1:6333"
    for size in ALL:
        corpus, _ = make(size, tok, data)
        run = runs[str(size)]
        name = run["collection"]
        assert name.startswith("eval_")
        with patch.object(service.settings, "QDRANT_COLLECTION", name):
            for sample, row in zip(samples, run["queries"], strict=True):
                assert row["id"] == sample["id"]
                q = sample["question"]
                docs = service.search_enterprise_knowledge(q, limit=15)
                texts = [d["source"] + "\n" + d["content"] for d in docs]
                for key, actual in (("vector_ids", texts),
                                    ("reranked_ids", rerank_documents(q, texts, top_n=15))):
                    expected = [corpus[i]["source"] + "\n" + corpus[i]["text"] for i in row[key]]
                    assert actual == expected, (size, row["id"], key)
        print(name, "verified", len(samples), "questions", flush=True)


if __name__ == "__main__":
    replay()
