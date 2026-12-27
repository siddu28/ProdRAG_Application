"""Replay one development and two boundary cases per setting through app services."""
import json
import logging
from unittest.mock import patch

from evals.fine_overlap.run import inputs, build, OUT, LABELS, DEPTH
from evals.fine_overlap.probes import probes
from app.services.retrieval import qdrant_service as service
from app.services.retrieval.ranking_service import rerank_documents


def replay():
    logging.getLogger("httpx").setLevel(logging.WARNING)
    assert service.settings.QDRANT_URL=="http://127.0.0.1:6333"
    tok,dev,data = inputs()
    samples = {r["id"]:r["question"] for r in dev+probes(data[1])}
    runs = [json.loads((OUT/name).read_bytes())["runs"] for name in ("run.json","boundary.json")]
    for label in LABELS:
        corpus,_ = build(label,tok,data)
        name = runs[0][label]["collection"]
        assert name.startswith("eval_") and name==runs[1][label]["collection"]
        rows = [q for run in runs for q in run[label]["queries"] if q["id"] in (31,"B03","B10")]
        assert len(rows)==3
        with patch.object(service.settings,"QDRANT_COLLECTION",name):
            for row in rows:
                q = samples[row["id"]]
                docs = service.search_enterprise_knowledge(q,limit=DEPTH)
                texts = [p["source"]+"\n"+p["content"] for p in docs]
                for field,actual in (("vector_ids",texts),("reranked_ids",rerank_documents(q,texts,top_n=DEPTH))):
                    expected = [corpus[i]["source"]+"\n"+corpus[i]["text"] for i in row[field]]
                    assert expected==actual, (label,row["id"],field)
        print(label,"verified",len(rows),"queries",flush=True)


if __name__=="__main__":
    replay()
