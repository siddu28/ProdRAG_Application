"""Phase 4. Replay only development questions on the five existing collections."""
from datetime import datetime, timezone
from importlib.metadata import version
import json
import logging
from pathlib import Path

from evals.chunking.corpus import HERE, OUT as PILOT_RUNS, load, make, digest
from evals.chunking.run import question, _get_ranker, QdrantClient, settings
from evals.chunking.score import ALL, judgments

DEV = HERE/"development.jsonl"
OUT = Path(__file__).resolve().parent/"results"


def inputs():
    tok,pilot,data=load()
    samples=[json.loads(line) for line in DEV.read_bytes().splitlines()]
    assert len(samples)==len({s["id"] for s in samples})==70
    assert all(s["split"]=="development" for s in samples)
    assert [s for s in samples if s["pilot"]]==pilot
    assert sum(s["answerable"] for s in samples)==63
    assert sum(s["answerable"] for s in pilot)==18
    return tok,samples,data


def verify_collection(client, name, corpus):
    assert name.startswith("eval_")
    params=client.get_collection(name).config.params.vectors
    assert params.size==384 and params.distance.value=="Cosine"
    assert client.count(name,exact=True).count==len(corpus)
    cursor=None
    ids=set()
    while True:
        points,cursor=client.scroll(name,limit=100,offset=cursor,with_payload=True,with_vectors=False)
        for p in points:
            assert p.payload==corpus[p.id], (name,p.id)
            ids.add(p.id)
        if cursor is None:
            break
    assert ids==set(corpus)


def main():
    logging.getLogger("httpx").setLevel(logging.WARNING)
    tok,samples,data=inputs()
    assert settings.QDRANT_URL=="http://127.0.0.1:6333"
    OUT.mkdir(exist_ok=True)
    path=OUT/"run.json"
    if path.exists():
        raise SystemExit("Archive existing development results before another live run.")
    client=QdrantClient(url=settings.QDRANT_URL,timeout=30)
    ranker=_get_ranker()
    corpora={}
    runs={}
    for size in ALL:
        prior=json.loads((PILOT_RUNS/f"run_{size}.json").read_bytes())
        old=prior["meta"]
        assert Path(ranker.model_dir).name==old["reranker"]
        assert all(version(pkg)==v for pkg,v in old["versions"].items())
        corpus,stats=make(size,tok,data)
        assert digest(json.dumps(corpus,sort_keys=True).encode())==old["corpus_hash"]
        verify_collection(client,old["collection"],corpus)
        for s in samples:
            spans,_,weights=judgments(s,corpus,data[1])
            assert bool(spans)==s["answerable"]==any(v>=.20 for v in weights.values()),(size,s["id"])
        corpora[size]=corpus
        runs[size]=dict(collection=old["collection"],corpus_hash=old["corpus_hash"],queries=[])
        print("Verified",old["collection"],stats["chunks"],flush=True)
    meta=dict(utc=datetime.now(timezone.utc).isoformat(),development_sha256=digest(DEV.read_bytes()),
              manifest_sha256=old["manifest_sha256"],versions=old["versions"],embedding=old["embedding"],
              reranker=old["reranker"],order="rotate one position per question")
    for size in ALL:
        question("Warm up document retrieval",client,runs[size]["collection"],ranker,corpora[size])
    for n,s in enumerate(samples):
        offset=n%len(ALL)
        for size in ALL[offset:]+ALL[:offset]:
            run=runs[size]
            result=question(s["question"],client,run["collection"],ranker,corpora[size])
            run["queries"].append(dict(id=s["id"],**result))
        if (n+1)%10==0:
            print((n+1)*5,"/ 350 retrievals",flush=True)
    client.close()
    path.write_bytes((json.dumps(dict(meta=meta,runs=runs),indent=2)+"\n").encode())


if __name__=="__main__":
    main()
