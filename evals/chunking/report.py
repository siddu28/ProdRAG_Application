"""Generate a self-contained, offline pilot dashboard."""
from pathlib import Path
import json

from evals.chunking.score import OUT, ALL, BUDGET, export, csv_file
import numpy as np


def changes(tables):
    """Paired exploratory 95% intervals over question IDs, not independent samples."""
    rows=[]
    rng=np.random.default_rng(2026)
    def scores(size,key):
        return np.array([q[key] for q in tables["questions"] if q["answerable"] and q["size"]==size])
    draw=rng.integers(0,18,size=(10000,18))
    for key in ["reranked_coverage","reranked_budget_coverage"]:
        for size in ALL[1:]:
            delta=scores(size,key)-scores(0,key)
            low,high=np.percentile(delta[draw].mean(axis=1),[2.5,97.5])
            rows.append(dict(size=size,metric=key,gain=delta.mean(),lower=low,upper=high,
                             better=int(sum(delta>0)),equal=int(sum(delta==0)),worse=int(sum(delta<0))))
    return rows


def report():
    tables=export()
    tables["paired"]=changes(tables)
    csv_file("paired",tables["paired"])
    payload=json.dumps({k:v for k,v in tables.items() if k!="candidates"},ensure_ascii=False).replace("<","\\u003c")
    page=(Path(__file__).with_name("template.html")).read_text(encoding="utf8")
    (OUT/"report.html").write_bytes(page.replace("__DATA__",payload).replace("__CAP__",f"{BUDGET:,}").encode())


if __name__=="__main__":
    report()
