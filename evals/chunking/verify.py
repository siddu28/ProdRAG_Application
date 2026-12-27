"""Read-only replay via the same retrieval functions as the Streamlit app."""
import csv
import logging
import json
from unittest.mock import patch

from evals.chunking.corpus import BASE, OUT, make, load
from evals.chunking.score import ALL, BUDGET, pack
from app.services.retrieval import qdrant_service as service
from app.services.retrieval.ranking_service import rerank_documents


def validate_saved():
    base=json.loads((OUT/"run_0.json").read_bytes())
    assert base["meta"]["baseline_positions_matched"]
    def read(path):
        with path.open(encoding="utf8") as f:
            return list(csv.DictReader(f))
    records=read(OUT/"metrics.csv")
    assert len(records)==40
    reference=read(BASE/"metrics.csv")
    for a,b in zip(reference,records[:8],strict=True):
        assert all(b[k]==v if k in ("stage","k") else abs(float(v)-float(b[k]))<1e-6
                   for k,v in a.items() if k!="n")
    assert len(read(OUT/"candidates.csv"))==1500
    questions=read(OUT/"questions.csv")
    assert len(questions)==100
    assert all(0<int(r["reranked_budget_used"])<=BUDGET for r in questions)
    assert all(bool(r["reranked_coverage"])==(r["answerable"]=="True") for r in questions)
    assert all(r["over_512"]=="0" for r in read(OUT/"comparison.csv")[1:])
    print("Offline checks passed",flush=True)


def replay():
    logging.getLogger("httpx").setLevel(logging.WARNING)
    tok,samples,data=load()
    for size in ALL:
        run=json.loads((OUT/f"run_{size}.json").read_bytes())
        name=run["meta"]["collection"]
        assert name.startswith("eval_")
        corpus,stats=make(size,tok,data)
        assert service.client.count(name,exact=True).count==len(corpus)
        with patch.object(service.settings,"QDRANT_COLLECTION",name):
            for s,row in zip(samples,run["queries"],strict=True):
                docs=service.search_enterprise_knowledge(s["question"],limit=15)
                inputs=[d["source"]+"\n"+d["content"] for d in docs]
                def expected(ids):
                    return [corpus[i]["source"]+"\n"+corpus[i]["text"] for i in ids]
                assert inputs==expected(row["vector_ids"]), (size,s["id"])
                ranked=rerank_documents(s["question"],inputs,top_n=15)
                assert ranked==expected(row["reranked_ids"]), (size,s["id"])
                formatted="".join("CONTENT: "+p+"\n\n" for p in ranked[:5])
                assert len(tok.encode(formatted,add_special_tokens=False).ids)==pack(tok,corpus,row["reranked_ids"][:5],10**6)[0]
        print(name,"verified",len(samples),"queries",flush=True)


if __name__=="__main__":
    validate_saved()
    replay()
