"""Reconstruct the development prompts from verified Phase 6.1 rankings offline."""
import json
from pathlib import Path
from unittest.mock import patch

from evals.fine_overlap.run import OUT as PRIOR, inputs, build, digest, FINAL, BUDGET
from evals.chunking.score import pack
from app.agents.nodes import responder

OUT = Path(__file__).resolve().parent/"results"
LABELS = ("448/16","448/0","256/32")
PILOT = (29,100)


def prepare():
    tok,samples,data = inputs()
    state = json.loads((PRIOR/"run.json").read_bytes())
    assert state["meta"]["sample_hash"]==digest(json.dumps(samples,sort_keys=True).encode())
    OUT.mkdir(exist_ok=True)
    rows = []
    for label in LABELS:
        corpus,stats = build(label,tok,data)
        run = state["runs"][label]
        assert run["corpus_hash"]==stats["corpus_hash"]
        for s,q in zip(samples,run["queries"],strict=True):
            assert s["split"]=="development" and s["id"]==q["id"]
            used,ends = pack(tok,corpus,q["reranked_ids"][:FINAL],BUDGET)
            docs = []
            for j,end in ends.items():
                p = corpus[j]
                docs.append("CONTENT: "+p["source"]+"\n"+p["text"][:end-p["start"]])
            question = s["question"]
            with patch.object(responder,"invoke",return_value="captured") as invoke, patch.object(responder,"get_stream_writer"):
                responder.generate_node(dict(current_query=question,documents=docs,plan=[],
                    messages=[dict(role="user",content=question)]))
            system,human = invoke.call_args.args[1]
            assert all(d in human[1] for d in docs) and used<=BUDGET
            messages = [dict(role="system",content=system[1]),dict(role="user",content=human[1])]
            rows.append(dict(id=s["id"],label=label,question=question,answerable=s["answerable"],
                             reference=s["reference"],contexts=docs,messages=messages,
                             retrieval_ms=q["total_ms"],bge_tokens=used))
    assert len(rows)==210
    rows.sort(key=lambda r:(r["id"] not in PILOT,r["id"]))
    (OUT/"inputs.json").write_text(json.dumps(rows,ensure_ascii=False),encoding="utf8")
    print(len(rows),"development contexts prepared")


if __name__=="__main__":
    prepare()
