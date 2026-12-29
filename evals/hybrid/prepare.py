"""Generate local inference inputs, omitted from saved experiment results."""
from evals.hybrid.optimize import dataset, fuse, OUT, json
from pathlib import Path

samples, corpus, _ = dataset()
rows = json.loads((OUT/"sweep.json").read_bytes())["rows"]
queries = []
for s,r in zip(samples,rows,strict=True):
    assert s["id"] == r["id"]
    wide = fuse(r,50,50,10)[:50]
    assert len(wide)==50
    queries.append(dict(id=r["id"], q=s["question"], order=list(dict.fromkeys(r["order"]+wide))))
texts = {i:p["source"]+"\n"+p["text"] for i,p in corpus.items()}
Path("storage/hybrid-workload.json").write_text(json.dumps(dict(queries=queries,texts=texts)))
