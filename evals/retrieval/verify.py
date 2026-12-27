"""Replay three queries at each depth and size using application retrieval services."""
import json
import logging
from unittest.mock import patch

from evals.retrieval.run import OUT, load_inputs
from app.services.retrieval import qdrant_service as service
from app.services.retrieval.ranking_service import rerank_documents


def replay():
    logging.getLogger("httpx").setLevel(logging.WARNING)
    assert service.settings.QDRANT_URL=="http://127.0.0.1:6333"
    _,samples,_,_,corpora = load_inputs()
    runs = json.loads((OUT/"run.json").read_bytes())["runs"]
    checks = [next(i for i,s in enumerate(samples) if s["answerable"] and s["pilot"]==pilot)
              for pilot in (True,False)]
    checks.append(next(i for i,s in enumerate(samples) if not s["answerable"]))
    for key,run in runs.items():
        corpus = corpora[run["label"]]
        assert run["collection"].startswith("eval_")
        with patch.object(service.settings,"QDRANT_COLLECTION",run["collection"]):
            for i in checks:
                row = run["queries"][i]
                assert samples[i]["id"]==row["id"]
                q = samples[i]["question"]
                docs = service.search_enterprise_knowledge(q,limit=run["depth"])
                texts = [d["source"]+"\n"+d["content"] for d in docs]
                ranked = rerank_documents(q,texts,top_n=run["depth"])
                for field,actual in (("vector_ids",texts),("reranked_ids",ranked)):
                    expected = [corpus[j]["source"]+"\n"+corpus[j]["text"] for j in row[field]]
                    assert actual==expected, (key,row["id"],field)
        print(key,"verified",len(checks),"queries",flush=True)


if __name__=="__main__":
    replay()
