"""Build a portable HTML report using only exported CSVs."""
import csv
from html import escape
from pathlib import Path

OUT = Path(__file__).resolve().parent / "results"
SIZES = ["0", "128", "256", "384", "448"]
LABELS = ["1,000 chars", "128", "256", "384", "448"]


def read(name):
    with (OUT / (name + ".csv")).open(encoding="utf8", newline="") as f:
        return list(csv.DictReader(f))


def pct(x):
    return f"{float(x):.2%}"


def table(head, rows):
    header = "".join(f"<th>{h}</th>" for h in head)
    body = "".join("<tr>" + "".join(f"<td>{v}</td>" for v in row) + "</tr>" for row in rows)
    return f"<div><table><thead><tr>{header}</tr></thead><tbody>{body}</tbody></table></div>"


def heat(x):
    return f'<span style="background:hsl({float(x)*155:.0f} 59% 90%)">{pct(x)}</span>'


def section(group):
    def subset(name):
        return [r for r in read(name) if r["group"] == group]
    comparison = subset("comparison")
    n = comparison[0]["answerable"]
    html = f'<section id="{group}"><p>Quality across {n} answerable questions · Timing across all questions in this selection</p>'
    html += "<h2>Evidence recovered</h2><p>Coverage measures how much annotated text reaches the context. Complete counts questions with all evidence present in the top five.</p>"
    html += table(["Chunk size", "Vector @15", "Vector @5", "Reranked @5", "Complete", "1,200 tokens"],
        ([label, pct(r["vector15_coverage"]), pct(r["vector5_coverage"]), heat(r["evidence_coverage"]),
          r["full_count"]+" / "+n, heat(r["budget_coverage"])] for label,r in zip(LABELS,comparison,strict=True)))
    html += "<h2>Cost per retrieval</h2><p>Embedding, vector search and reranking in milliseconds. Tokens estimate the top five formatted chunks using the embedding tokenizer.</p>"
    html += table(["Chunk size","Mean tokens","Mean ms","Median ms","P95 ms"],
        ([label]+[round(float(r[k])) for k in ("tokens","mean","p50","p95")] for label,r in zip(LABELS,comparison)))
    html += "<h2>Ranking quality</h2>"
    metrics = subset("metrics")
    for stage,k in dict.fromkeys((r["stage"],r["k"]) for r in metrics):
        rows = [r for r in metrics if (r["stage"],r["k"]) == (stage,k)]
        opened = " open" if (stage,k)==("reranked","5") else ""
        html += f"<details{opened}><summary>{stage.title()} @{k}</summary>"
        html += table(["Size","Recall","Precision","Hit rate","MRR","nDCG","Coverage"],
            ([label,pct(r["recall"]),pct(r["precision"]),pct(r["hit"]),round(float(r["mrr"]),3),
              round(float(r["ndcg"]),3),pct(r["evidence_coverage"])] for label,r in zip(LABELS,rows)))+"</details>"
    html += "<h2>Paired differences</h2><p>Percentage points against the selected reference. Intervals use 10,000 bootstrap samples of questions. A range crossing zero leaves the direction uncertain.</p>"
    for ref in ("0","256"):
        for key,title in [("reranked_evidence_coverage","Top five"),("reranked_budget_coverage","1,200 tokens")]:
            rows = [r for r in subset("paired") if r["reference"]==ref and r["metric"]==key]
            html += f'<details><summary>{title} compared with {LABELS[SIZES.index(ref)]}</summary>'
            html += table(["Size","Difference","95% low","95% high","Better","Equal","Worse"],
                ([LABELS[SIZES.index(r["size"])]] + [f'{100*float(r[k]):+.2f}' for k in ("gain","lower","upper")]
                 + [r["better"],r["equal"],r["worse"]] for r in rows))+"</details>"
    html += "<h2>Top-five evidence by question</h2><p>Expand a group to compare the same cases across chunk sizes. Questions with the lowest coverage appear first.</p>"
    for dim in ("category","format","document","question"):
        if dim=="question":
            rows = [r for r in read("questions") if r["answerable"]=="True" and
                    (group=="development70" or (r["pilot"]=="True")==(group=="pilot20"))]
            for r in rows:
                r["label"] = r["id"]+" · "+r["question"]
        else:
            rows = [r for r in subset("segments") if r["dimension"]==dim]
        grid = {}
        for r in rows:
            label = escape(r["label"]) + (" ("+r["n"]+")" if "n" in r else "")
            grid.setdefault(label,{})[r["size"]] = float(r["reranked_evidence_coverage"])
        html += f"<details><summary>{dim.title()} · {len(grid)}</summary>"
        html += table([dim.title()]+LABELS, ([label]+[heat(values[s]) for s in SIZES]
            for label,values in sorted(grid.items(),key=lambda p:sum(p[1].values()))))+"</details>"
    return html+"</section>"


if __name__ == "__main__":
    page = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Phase 4 · Retrieval validation</title><style>
body{font:16px/1.5 system-ui;background:#f4f6fa;color:#162c46;max-width:1060px;margin:4% auto;padding:0 3%}
h1{font-size:clamp(2rem,5vw,3.4rem);letter-spacing:-.05em;margin:.2em 0}
b,summary{color:#076a64}p{color:#4c6078}h2{margin:1.4em 0 .1em;letter-spacing:-.03em}
div,details{overflow:auto;background:white;border-radius:12px;margin:8px 0}
table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums;font-size:14px}
th,td{text-align:right;padding:12px;border-bottom:1px solid #edf1f5;white-space:nowrap}
th:first-child,td:first-child{text-align:left;white-space:normal;min-width:100px}
tr:hover,th{background:#e7eef5}span{padding:4px 7px;border-radius:5px}
summary,label{cursor:pointer;font-weight:600;padding:11px 15px}
input{position:absolute;opacity:0}label{display:inline-block;border-radius:12px}
input:checked+label{background:#125950;color:white}input:focus-visible+label{outline:3px solid orange}
section{display:none}#a:checked~#new50,#b:checked~#development70,#c:checked~#pilot20{display:block}
</style><body><b>ENTERPRISE RAG &nbsp; / &nbsp; PHASE 04</b><h1>Retrieval validation</h1>
<p>11 documents · 5 chunk settings · 350 retrievals · 30 final questions reserved</p>
<input type=radio name=g id=a checked><label for=a>New 50</label>
<input type=radio name=g id=b><label for=b>All 70</label>
<input type=radio name=g id=c><label for=c>Pilot 20</label>"""
    page += "".join(section(g) for g in ("new50","development70","pilot20"))
    (OUT/"report.html").write_text(page+"</body></html>",encoding="utf8")
