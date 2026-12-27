"""Phase 5. Reuse frozen controls and index only new overlap settings."""
from datetime import datetime, timezone
from importlib.metadata import version
import json
import logging
from pathlib import Path
from uuid import uuid4

from evals.development.run import DEV, OUT as PRIOR, inputs, verify_collection, digest, make
from evals.chunking.run import QdrantClient, settings, question, embed, index, _get_ranker, timed

OUT = Path(__file__).resolve().parent / "results"
CONFIGS = [(128,16)] + [(s, s*i//8) for s in (256,448) for i in range(4)]


def key(s, o):
    return f"{s}/{o}"


def save(path, data):
    temp = path.with_suffix(".tmp")
    temp.write_bytes(json.dumps(data, indent=1).encode())
    temp.replace(path)


def main():
    logging.getLogger("httpx").setLevel(logging.WARNING)
    OUT.mkdir(exist_ok=True)
    path = OUT / "run.json"
    tok, samples, data = inputs()
    prior = json.loads((PRIOR / "run.json").read_bytes())
    meta = prior["meta"]
    assert digest(DEV.read_bytes()) == meta["development_sha256"]
    assert digest((DEV.parent/"manifest.json").read_bytes()) == meta["manifest_sha256"]
    assert all(version(k)==v for k,v in meta["versions"].items())
    assert settings.QDRANT_URL == "http://127.0.0.1:6333"
    client = QdrantClient(url=settings.QDRANT_URL, timeout=60)
    ranker = _get_ranker()
    assert Path(ranker.model_dir).name == meta["reranker"]
    state = json.loads(path.read_bytes()) if path.exists() else dict(
        meta=dict(meta, utc=datetime.now(timezone.utc).isoformat(), order="rotate new variants per question"),
        runs={})
    assert all(state["meta"][k]==v for k,v in meta.items() if k not in ("utc","order"))
    runs = state["runs"]
    settings_data = {}
    for s,o in CONFIGS:
        k = key(s,o)
        corpus, stats = make(s,tok,data,o)
        assert not stats["over_512"] and not stats["duplicates"] and stats["max_tokens"]<=s, (k,stats)
        settings_data[k] = corpus, stats
        print(k,stats,flush=True)
        if o==s//8:
            runs[k] = dict(prior["runs"][str(s)], origin="phase4", **stats)
    corpora = {}
    for s,o in CONFIGS:
        k = key(s,o)
        corpus, stats = settings_data[k]
        if o!=s//8:
            corpora[k] = corpus
        h = digest(json.dumps(corpus,sort_keys=True).encode())
        if k not in runs:
            name = f"eval_overlap_{s}_{o}"
            if client.collection_exists(name):
                name += "_"+uuid4().hex[:10]
            print("Embedding",name,flush=True)
            vectors, ms = timed(embed,corpus)
            _, index_ms = timed(index,client,name,corpus,vectors)
            runs[k] = dict(collection=name, corpus_hash=h, queries=[], origin="phase5",
                           embedding_ms=ms,index_ms=index_ms,**stats)
        row = runs[k]
        assert row["corpus_hash"] == h
        verify_collection(client,row["collection"],corpus)
        assert [q["id"] for q in row["queries"]] == [q["id"] for q in samples[:len(row["queries"])]]
        save(path,state)
    keys = list(corpora)
    for k in keys:
        question("Warm up document retrieval",client,runs[k]["collection"],ranker,corpora[k])
    for n,sample in enumerate(samples):
        offset = n%len(keys)
        for k in keys[offset:]+keys[:offset]:
            row = runs[k]
            if len(row["queries"])<=n:
                result = question(sample["question"],client,row["collection"],ranker,corpora[k])
                row["queries"].append(dict(id=sample["id"],**result))
        save(path,state)
        if (n+1)%5==0:
            print(n+1,"/ 70 questions",flush=True)
    client.close()


if __name__=="__main__":
    main()
