"""Phase 6. Time every candidate depth independently on frozen evaluation collections."""
from datetime import datetime, timezone
from importlib.metadata import version
import json
import logging
from time import sleep
from pathlib import Path

from evals.overlap.run import (DEV, OUT as PRIOR, QdrantClient, settings, _get_ranker,
                               digest, inputs, make, question, save, verify_collection)

OUT = Path(__file__).resolve().parent / "results"
LABELS = ("128/16", "256/32", "448/0")
DEPTHS = (10,15,20,30)
FINAL = (3,5,7,10)
BUDGETS = (1200,1800,2400)


def load_inputs():
    tok, samples, data = inputs()
    prior = json.loads((PRIOR/"run.json").read_bytes())
    meta = prior["meta"]
    assert digest(DEV.read_bytes()) == meta["development_sha256"]
    assert digest((DEV.parent/"manifest.json").read_bytes()) == meta["manifest_sha256"]
    corpora = {}
    for label in LABELS:
        size, overlap = map(int,label.split("/"))
        corpus,_ = make(size,tok,data,overlap)
        assert digest(json.dumps(corpus,sort_keys=True).encode()) == prior["runs"][label]["corpus_hash"]
        corpora[label] = corpus
    return tok, samples, data, prior, corpora


def main():
    logging.getLogger("httpx").setLevel(logging.WARNING)
    OUT.mkdir(exist_ok=True)
    path = OUT/"run.json"
    _, samples, _, prior, corpora = load_inputs()
    meta = prior["meta"]
    assert all(version(k)==v for k,v in meta["versions"].items())
    assert settings.QDRANT_URL == "http://127.0.0.1:6333"
    client = QdrantClient(url=settings.QDRANT_URL, timeout=60)
    ranker = _get_ranker()
    assert Path(ranker.model_dir).name == meta["reranker"]
    state = json.loads(path.read_bytes()) if path.exists() else dict(
        meta=dict(meta,utc=datetime.now(timezone.utc).isoformat(),order="rotate twelve settings per question"),
        runs={})
    assert all(state["meta"][k]==v for k,v in meta.items() if k not in ("utc","order"))
    runs = state["runs"]
    keys = []
    for label in LABELS:
        control = prior["runs"][label]
        name = control["collection"]
        verify_collection(client,name,corpora[label])
        print("Verified",name,flush=True)
        for depth in DEPTHS:
            k = f"{label}-{depth}"
            keys.append(k)
            run = runs.setdefault(k,dict(label=label, depth=depth, collection=name,
                                          corpus_hash=control["corpus_hash"], queries=[]))
            assert (run["label"],run["depth"],run["collection"])==(label,depth,name)
            assert [q["id"] for q in run["queries"]]==[s["id"] for s in samples[:len(run["queries"])]]
            question("Warm up document retrieval",client,name,ranker,corpora[label],depth)
    for i,s in enumerate(samples):
        offset = i % len(keys)
        for k in keys[offset:]+keys[:offset]:
            run = runs[k]
            if len(run["queries"]) == i:
                row = question(s["question"],client,run["collection"],ranker,
                               corpora[run["label"]],run["depth"])
                run["queries"].append(dict(id=s["id"],**row))
        # A Windows file reader can briefly lock the checkpoint during replacement.
        for attempt in range(8):
            try:
                save(path,state)
                break
            except PermissionError:
                if attempt == 7:
                    raise
                sleep(0.25*(attempt+1))
        if (i+1)%5==0:
            print(i+1,"/ 70 questions",flush=True)
    client.close()


if __name__=="__main__":
    main()
