"""Phase 8. Run the locked development winner once on the untouched test split."""
import os
os.environ["RAGAS_DO_NOT_TRACK"]="true"
import asyncio
from datetime import datetime,timezone
from importlib.metadata import version
import json
import logging
from pathlib import Path
from unittest.mock import patch

from evals.fine_overlap.run import (build,inputs,DEV,verify_collection,checkpoint,digest,
                                    QdrantClient,settings,question,_get_ranker,OUT as PREV)
from evals.answers.prepare import responder,pack
from evals.answers.generate import OUT as DEVELOPMENT
from evals.chunking.score import judgments,bounded,metrics
from evals.development.score import export
from evals.golden.build import TEST

OUT = Path(__file__).resolve().parent/"results"
LOCK = DEVELOPMENT/"reduced/selected.json"
TEST_FILE = DEV.parent/"test.jsonl"


def prepare():
    tok,dev,data = inputs()
    cfg = json.loads(LOCK.read_bytes())
    label = f"{cfg['chunk_tokens']}/{cfg['overlap_tokens']}"
    assert label=="256/32" and cfg["splitter"]=="RecursiveCharacterTextSplitter"
    assert (cfg["candidate_count"],cfg["final_k"],cfg["context_budget_bge_tokens"])==(30,10,2400)
    prev = json.loads((PREV/"run.json").read_bytes())
    meta = prev["meta"]
    assert all(version(k)==v for k,v in meta["versions"].items())
    assert cfg["embedding"]==meta["embedding"] and cfg["reranker"]==meta["reranker"]
    assert cfg["collection"]==prev["runs"][label]["collection"]
    assert cfg["model"]==settings.LOCAL_GROQ_MODEL
    corpus,stats = build(label,tok,data)
    assert stats["corpus_hash"]==cfg["corpus_hash"]
    samples = list(map(json.loads,TEST_FILE.read_bytes().splitlines()))
    assert len(samples)==len(TEST)==30 and {s["id"] for s in samples}==TEST
    assert all(s["split"]=="test" and not s["pilot"] for s in samples)
    assert not {s["question"] for s in dev}.intersection(s["question"] for s in samples)
    assert sum(s["answerable"] for s in samples)==27
    return tok,samples,data,corpus,cfg


def prompt(s,docs):
    with patch.object(responder,"invoke",return_value="captured") as invoke, patch.object(responder,"get_stream_writer"):
        responder.generate_node(dict(current_query=s["question"],documents=docs,plan=[],
            messages=[dict(role="user",content=s["question"])]))
    system,human = invoke.call_args.args[1]
    assert all(d in human[1] for d in docs)
    return [dict(role="system",content=system[1]),dict(role="user",content=human[1])]


def retrieve(samples,corpus,cfg):
    path = OUT/"run.json"
    state = json.loads(path.read_bytes()) if path.exists() else dict(config=cfg,
        utc=datetime.now(timezone.utc).isoformat(),test_hash=digest(TEST_FILE.read_bytes()),queries=[])
    assert state["config"]==cfg and state["test_hash"]==digest(TEST_FILE.read_bytes())
    queries = state["queries"]
    assert [q["id"] for q in queries]==[s["id"] for s in samples[:len(queries)]]
    if len(queries)<len(samples):
        assert settings.QDRANT_URL=="http://127.0.0.1:6333"
        client = QdrantClient(url=settings.QDRANT_URL,timeout=60)
        name = cfg["collection"]
        verify_collection(client,name,corpus)
        ranker = _get_ranker()
        assert Path(ranker.model_dir).name==cfg["reranker"]
        print("Verified",len(corpus),"chunks",flush=True)
        question("Warm up document retrieval",client,name,ranker,corpus,cfg["candidate_count"])
        for s in samples[len(queries):]:
            q = question(s["question"],client,name,ranker,corpus,cfg["candidate_count"])
            queries.append(dict(id=s["id"],**q))
            checkpoint(path,state)
            if len(queries)%5==0:
                print(len(queries),"/ 30",flush=True)
        client.close()
    return queries


async def main():
    logging.getLogger("httpx").setLevel(logging.WARNING)
    OUT.mkdir(exist_ok=True)
    tok,samples,data,corpus,cfg = prepare()
    queries = retrieve(samples,corpus,cfg)
    from ragas import SingleTurnSample
    from ragas.metrics._context_precision import IDBasedContextPrecision
    from ragas.metrics._context_recall import IDBasedContextRecall
    precision,recall = IDBasedContextPrecision(),IDBasedContextRecall()
    rows,contexts = [],[]
    for s,q in zip(samples,queries,strict=True):
        v,r = q["vector_ids"],q["reranked_ids"]
        assert len(set(v))==len(v)==30 and sorted(v)==sorted(r)
        used,ends = pack(tok,corpus,r[:cfg["final_k"]],cfg["context_budget_bge_tokens"])
        docs = ["CONTENT: "+corpus[i]["source"]+"\n"+corpus[i]["text"][:end-corpus[i]["start"]]
                for i,end in ends.items()]
        rows.append(dict(id=s["id"],label="256/32",question=s["question"],answerable=s["answerable"],
                         reference=s["reference"],contexts=docs,messages=prompt(s,docs),
                         retrieval_ms=q["total_ms"],bge_tokens=used))
        item = dict(id=s["id"],domain=s["domain"],category=s["category"],answerable=s["answerable"],
                    retrieval_ms=q["total_ms"],tokens=used,chunks=len(ends))
        if s["answerable"]:
            spans,overlap,weights = judgments(s,corpus,data[1])
            relevant = {i for i,w in weights.items() if w>=.2}
            ids = []
            for i,end in ends.items():
                visible = any(sum(x<end for x in positions)/len(spans[j])>=.2
                              for j,positions in overlap.get(i,{}).items())
                ids.append(str(i) if visible else f"miss-{i}")
            refs = {str(i) for i in relevant}
            sample = SingleTurnSample(retrieved_context_ids=ids,reference_context_ids=sorted(refs))
            p = await precision.single_turn_ascore(sample)
            rc = await recall.single_turn_ascore(sample)
            hits = len(set(ids)&refs)
            assert abs(p-hits/len(ids))<1e-6 and abs(rc-hits/len(refs))<1e-6
            item.update(precision=p,recall=rc,hits=hits,relevant=len(refs),
                        vector_coverage=metrics(v,spans,overlap,relevant)["evidence_coverage"],
                        top10_coverage=metrics(r[:10],spans,overlap,relevant)["evidence_coverage"],
                        **bounded(spans,overlap,ends))
        contexts.append(item)
    export(dict(context=contexts),OUT)
    checkpoint(OUT/"inputs.json",rows)


if __name__=="__main__":
    asyncio.run(main())
