"""Summarize only measured values. Missing scores stay empty."""
import csv
from html import escape
import json
from statistics import mean
from evals.answers.generate import OUT,load,signature
from evals.answers.check import JUDGE

METRICS = ("faithfulness","correctness","relevancy","context_recall","context_precision")


def table(headers,rows):
    head = "".join(f"<th>{x}</th>" for x in headers)
    body = "".join("<tr>"+"".join(f"<td>{x}</td>" for x in row)+"</tr>" for row in rows)
    return f"<article><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></article>"


def build():
    inputs = {signature(s):s for s in json.loads((OUT/"inputs.json").read_bytes())}
    contexts = list(csv.DictReader((OUT/"context.csv").open(encoding="utf8")))
    scores = {(r["key"],r["metric"]):r["value"] for r in load("scores.jsonl") if r["judge"]==JUDGE}
    reviews = {r["key"]:r for r in load("reviews.jsonl")}
    rows = []
    for a in load("answers.jsonl"):
        s = inputs[a["input_hash"]]
        assert s["id"]==a["id"] and s["label"]==a["label"]
        metrics = {k:scores.get((a["key"],k),"") for k in METRICS}
        review = reviews.get(a["key"],{})
        rows.append(dict(label=s["label"],id=s["id"],answerable=s["answerable"],**metrics,
                         abstained=review.get("abstained",""),input_tokens=a["input_tokens"],
                         output_tokens=a["output_tokens"],generation_ms=a["ms"],
                         estimated_retrieval_and_generation_ms=round(s["retrieval_ms"]+a["ms"],1),
                         question=s["question"],reference=s["reference"],answer=a["answer"]))
    with (OUT/"answers.csv").open("w",encoding="utf8",newline="") as f:
        w = csv.DictWriter(f,fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    page = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Phase 7 · Answer evaluation</title><style>
body{font:16px/1.55 system-ui;color:#132f48;background:#f3f6fa;max-width:1100px;margin:3% auto;padding:0 3%}
b,summary{color:#096c61}h1{font-size:38px;letter-spacing:-.04em;margin:5px 0}h2{margin-bottom:4px}p{color:#52647a}
article,details{overflow:auto;background:white;border-radius:12px;margin:12px 0;padding:14px}
td,th{border-bottom:1px solid #e3ebf2;padding:10px;white-space:nowrap}th{background:#e4edf6}
table{width:100%;border-collapse:collapse;text-align:right;font-variant-numeric:tabular-nums}summary{cursor:pointer;font-weight:bold}
pre{white-space:pre-wrap;overflow-wrap:anywhere;font:15px/1.6 system-ui}</style>
<body><b>ENTERPRISE RAG &nbsp; / &nbsp; PHASE 07</b><h1>Answer evaluation</h1>"""
    page += f"<p>{len(rows)} of {len(inputs)} development answers generated · 30 held-out questions reserved</p>"
    page += "<h2>Retrieval across the development set</h2><p>RAGAS ID metrics compare delivered chunk IDs with annotated evidence. Coverage measures the share of annotated text recovered.</p>"
    leaders = []
    for label in dict.fromkeys(r["label"] for r in contexts):
        subset = [r for r in contexts if r["label"]==label]
        leaders.append([label,len(subset)]+[f"{mean(float(r[k]) for r in subset):.2%}" for k in ("precision","recall","coverage")])
    page += table(["Setting","Scored","ID precision","ID recall","Coverage"],leaders)
    page += "<h2>Groq answers</h2><p>Only answerable cases receive RAGAS answer scores. Dashes indicate unmeasured or inapplicable metrics. Timing covers generation only.</p>"
    page += table(["Setting","ID","Faithfulness","Correctness","Relevancy","Abstained","Input","Output","ms"],
        ([r["label"],r["id"]]+[f"{r[k]:.3f}" if r[k]!="" else "—" for k in METRICS[:3]]+
         [str(r["abstained"]) or "—",r["input_tokens"],r["output_tokens"],round(r["generation_ms"])] for r in rows))
    page += "<h2>Review responses</h2>"
    for r in rows:
        page += f'<details><summary>{r["label"]} · {escape(r["question"])}</summary><p>Reference · {escape(r["reference"])}</p><pre>{escape(r["answer"])}</pre></details>'
    (OUT/"report.html").write_text(page+"</body></html>",encoding="utf8")


if __name__=="__main__":
    build()
