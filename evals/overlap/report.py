"""Create a standalone, filterable HTML report from the overlap results."""
import csv
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "results"


def read(name):
    with (OUT / f"{name}.csv").open(encoding="utf8",newline="") as f:
        return list(csv.DictReader(f))


def build():
    results = {k:read(k) for k in ("comparison","paired","metrics","segments")}
    results["questions"] = [{k:r[k] for k in ("id","size","pilot","question","category",
                            "reranked_evidence_coverage","reranked_budget_coverage")}
                            for r in read("questions") if r["answerable"]=="True"]
    payload = json.dumps(results,ensure_ascii=False).replace("<",r"\u003c")
    template = (HERE/"template.html").read_text(encoding="utf8")
    (OUT/"report.html").write_text(template.replace("__DATA__",payload),encoding="utf8")


if __name__=="__main__":
    build()
