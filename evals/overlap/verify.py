"""Replay a deterministic sample including largest gains and losses via app services."""
import json
import logging
from unittest.mock import patch

from evals.overlap.run import OUT, inputs, make, CONFIGS, key
from evals.overlap.report import read
from app.services.retrieval import qdrant_service as service
from app.services.retrieval.ranking_service import rerank_documents


def replay():
    logging.getLogger("httpx").setLevel(logging.WARNING)
    assert service.settings.QDRANT_URL == "http://127.0.0.1:6333"
    tok, samples, data = inputs()
    runs = json.loads((OUT/"run.json").read_bytes())["runs"]
    scores = {(r["size"],int(r["id"])):float(r["reranked_evidence_coverage"])
              for r in read("questions") if r["answerable"]=="True"}
    for size,target in CONFIGS:
        name,ref = key(size,target),key(size,size//8)
        corpus,_ = make(size,tok,data,target)
        run = runs[name]
        assert run["collection"].startswith("eval_")
        order = sorted((i for s,i in scores if s==name), key=lambda i:scores[name,i]-scores[ref,i])
        check = order[:2]+order[-2:]+[s["id"] for s in samples if not s["answerable"]][:1]
        with patch.object(service.settings,"QDRANT_COLLECTION",run["collection"]):
            for sample,row in zip(samples,run["queries"],strict=True):
                if sample["id"] not in check:
                    continue
                q = sample["question"]
                docs = service.search_enterprise_knowledge(q,limit=15)
                texts = [d["source"]+"\n"+d["content"] for d in docs]
                for field,actual in (("vector_ids",texts),("reranked_ids",rerank_documents(q,texts,top_n=15))):
                    expected = [corpus[i]["source"]+"\n"+corpus[i]["text"] for i in row[field]]
                    assert actual==expected, (name,row["id"],field)
        print(name,"verified",check,flush=True)


if __name__=="__main__":
    replay()
