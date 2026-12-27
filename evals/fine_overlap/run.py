"""Phase 6.1. Fixed 30-candidate retrieval for development and boundary probes."""
from datetime import datetime, timezone
from importlib.metadata import version
import json
import logging
from pathlib import Path
import sys
from time import sleep
from uuid import uuid4

from evals.overlap.run import (OUT as OLD, DEV, inputs, make, digest, QdrantClient, settings,
                               _get_ranker, index, question, save, verify_collection)
from evals.retrieval.run import OUT as PRIOR
from evals.baseline.run import embed_texts

HERE = Path(__file__).resolve().parent
OUT = HERE/"results"
LABELS = ("256/32","448/0","448/16","448/32","448/48","448/56")
CONTROLS = ("256/32","448/0")
DEPTH = 30
FINAL = 10
BUDGET = 2400


def build(label,tok,data):
    size,overlap = map(int,label.split("/"))
    corpus,stats = make(size,tok,data,overlap)
    assert not stats["over_512"] and not stats["duplicates"] and stats["max_tokens"]<=size
    return corpus,dict(stats,corpus_hash=digest(json.dumps(corpus,sort_keys=True).encode()))


def checkpoint(path,state):
    for i in range(8):
        try:
            save(path,state)
            return
        except PermissionError:
            if i==7:
                raise
            sleep(.25*(i+1))


def main(boundary):
    logging.getLogger("httpx").setLevel(logging.WARNING)
    OUT.mkdir(exist_ok=True)
    path = OUT/("boundary.json" if boundary else "run.json")
    tok,samples,data = inputs()
    prior = json.loads((PRIOR/"run.json").read_bytes())
    existing = json.loads((OLD/"run.json").read_bytes())["runs"]
    meta = prior["meta"]
    assert digest(DEV.read_bytes())==meta["development_sha256"]
    assert digest((DEV.parent/"manifest.json").read_bytes())==meta["manifest_sha256"]
    assert all(version(pkg)==v for pkg,v in meta["versions"].items())
    if boundary:
        from evals.fine_overlap.probes import probes
        samples = probes(data[1])
        existing = json.loads((OUT/"run.json").read_bytes())["runs"]
    signature = digest(json.dumps(samples,sort_keys=True).encode())
    state = json.loads(path.read_bytes()) if path.exists() else dict(
        meta=dict(meta,utc=datetime.now(timezone.utc).isoformat(),sample_hash=signature,
                  order="rotate live settings per question"),runs={})
    assert state["meta"]["sample_hash"]==signature
    assert settings.QDRANT_URL=="http://127.0.0.1:6333"
    client = QdrantClient(url=settings.QDRANT_URL,timeout=60)
    ranker = _get_ranker()
    assert Path(ranker.model_dir).name==meta["reranker"]
    runs,corpora,cache = state["runs"],{},{}
    for label in LABELS:
        corpus,stats = build(label,tok,data)
        print(label,stats["chunks"],stats["mean_overlap"],flush=True)
        if not boundary and label in CONTROLS:
            prev = prior["runs"][f"{label}-{DEPTH}"]
            assert prev["corpus_hash"]==stats["corpus_hash"]
            runs[label] = dict(stats,collection=prev["collection"],queries=prev["queries"],origin="phase6")
        else:
            corpora[label] = corpus
        if label not in runs:
            if label in existing:
                assert existing[label]["corpus_hash"]==stats["corpus_hash"]
                name = existing[label]["collection"]
            else:
                assert not boundary
                name = "eval_fine_"+label.replace("/","_")
                if client.collection_exists(name):
                    name += "_"+uuid4().hex[:10]
                texts = [p["text"] for p in corpus.values()]
                missing = list(dict.fromkeys(t for t in texts if t not in cache))
                print("Embedding",len(missing),"new passages",flush=True)
                for i in range(0,len(missing),4):
                    batch = missing[i:i+4]
                    cache.update(zip(batch,embed_texts(batch),strict=True))
                index(client,name,corpus,[cache[t] for t in texts])
            runs[label] = dict(stats,collection=name,queries=[],origin="live")
        run = runs[label]
        assert run["corpus_hash"]==stats["corpus_hash"]
        verify_collection(client,run["collection"],corpus)
        assert [q["id"] for q in run["queries"]]==[s["id"] for s in samples[:len(run["queries"])]]
        checkpoint(path,state)
    keys = list(corpora)
    for k in keys:
        question("Warm up document retrieval",client,runs[k]["collection"],ranker,corpora[k],DEPTH)
    for i,s in enumerate(samples):
        start = i%len(keys)
        for k in keys[start:]+keys[:start]:
            run = runs[k]
            if len(run["queries"])==i:
                row = question(s["question"],client,run["collection"],ranker,corpora[k],DEPTH)
                run["queries"].append(dict(id=s["id"],**row))
        checkpoint(path,state)
        if (i+1)%5==0 or i+1==len(samples):
            print(i+1,"/",len(samples),flush=True)
    client.close()


if __name__=="__main__":
    main("--boundary" in sys.argv)
