"""Build a portable report with no network dependencies."""
import csv
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE/"results"


def read(name):
    with (OUT/(name+".csv")).open(encoding="utf8",newline="") as f:
        return list(csv.DictReader(f))


def build():
    comparison,rankings = read("comparison"),read("ranking")
    def key(r):
        return (r["group"],r["label"],r["depth"],r["stage"],r["k"])
    metrics = {key(r):r for r in rankings}
    rows = []
    for r in comparison:
        m = metrics[key(r)]
        obj = {k:r[k] for k in ("group","label","stage")}
        obj.update({k:float(r[k]) for k in ("n","depth","k","budget","coverage","full","tokens",
                                          "chunks","p50","p95","gain","lower","upper","better","worse")})
        obj.update({k:float(m[k]) for k in ("recall","precision","mrr","ndcg","hit","evidence_coverage")})
        rows.append(obj)
    template = (HERE/"template.html").read_text(encoding="utf8")
    payload = json.dumps(rows,separators=(",",":")).replace("<",r"\u003c")
    (OUT/"report.html").write_text(template.replace("__DATA__",payload),encoding="utf8")


if __name__=="__main__":
    build()
