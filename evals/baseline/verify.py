"""Replay the pilot through the application retrieval functions without touching live collections."""
import csv
import json
from unittest.mock import patch
from bs4 import BeautifulSoup

from evals.baseline.run import OUT, PILOT, passages, read_corpus
from app.services.retrieval import qdrant_service as service
from app.services.retrieval.ranking_service import rerank_documents


def main():
    data = json.loads((OUT/"run.json").read_bytes())
    name = data["meta"]["collection"]
    assert name.startswith("eval_baseline") and name!=service.settings.QDRANT_COLLECTION
    corpus = passages(*read_corpus())
    assert service.client.count(name,exact=True).count==len(corpus)
    samples = [json.loads(line) for line in PILOT.read_bytes().splitlines()]
    report = BeautifulSoup((OUT/"report.html").read_bytes().decode(),"html.parser")
    assert len(report.select(".question"))==20
    assert len(report.select(".question details"))==300+sum(len(s["evidence"]) for s in samples)
    with (OUT/"per_question_metrics.csv").open(encoding="utf8") as f:
        scores=list(csv.DictReader(f))
    assert len(scores)==144 and {int(x["id"]) for x in scores}=={s["id"] for s in samples if s["answerable"]}
    with patch.object(service.settings,"QDRANT_COLLECTION",name):
        for sample,row in zip(samples,data["queries"],strict=True):
            query=sample["question"]
            docs=service.search_enterprise_knowledge(query,limit=15)
            texts=[d["source"]+"\n"+d["content"] for d in docs]
            def expected(ids):
                return [corpus[i]["source"]+"\n"+corpus[i]["text"] for i in ids]
            assert texts==expected(row["vector_ids"]),sample["id"]
            ranked=rerank_documents(query,texts,top_n=5)
            assert ranked==expected(row["reranked_ids"]),sample["id"]
    print("Verified 20 queries, 300 candidates, 100 final positions and 144 metric rows.")


if __name__=="__main__":
    main()
