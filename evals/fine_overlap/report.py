"""Standalone comparison of development scores and diagnostic boundary cases."""
import csv
from html import escape
from pathlib import Path

OUT = Path(__file__).resolve().parent/"results"


def read(name):
    with (OUT/(name+".csv")).open(encoding="utf8",newline="") as f:
        return list(csv.DictReader(f))


def pct(v):
    return f"{float(v):.2%}"


def table(headers,rows):
    head = "".join(f"<th>{v}</th>" for v in headers)
    body = "".join("<tr>"+"".join(f"<td>{v}</td>" for v in row)+"</tr>" for row in rows)
    return f"<article><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></article>"


def section(group,tab):
    rows = [r for r in read("comparison") if r["group"]==group]
    labels = [r["label"] for r in rows]
    n = rows[0]["n"]
    boundary = group not in ("development70","beyond_pilot50")
    leader = max(float(r["coverage"]) for r in rows)
    winners = ", ".join(r["label"] for r in rows if float(r["coverage"])==leader)
    title = "Diagnostic questions" if boundary else "Development questions"
    html = f'<section id="panel{tab}"><aside>{title} · {n} scored &nbsp; / &nbsp; <strong>{winners} · {pct(leader)} highest coverage</strong></aside>'
    html += "<h2>Evidence delivered</h2><p>Size / requested overlap in tokens. Actual overlap averages consecutive chunks. Complete counts questions with all annotated evidence in the packed context.</p>"
    html += table(["Setting","Actual overlap","Index size","Vector @30","Reranked @10","Packed coverage","Complete"],
        ([r["label"],r["actual"],r["index_chunks"],pct(r["vector_coverage"]),pct(r["top10_coverage"]),
          "<strong>"+pct(r["coverage"])+"</strong>",r["full"]+" / "+n] for r in rows))
    if boundary:
        html += "<p>Each question needs two passages. Single chunk counts cases where any indexed chunk contains both, regardless of retrieval. The sample deliberately targets breaks and is too small to estimate production accuracy.</p>"
        html += table(["Setting","Single chunk","Complete after packing"],
                      ([r["label"],r["single"],r["full"]] for r in rows))
    html += "<h2>Retrieval cost</h2><p>Repeated text measures duplicate source positions. Tokens use the BGE tokenizer. Earlier Phase 6 timings were collected in a separate run.</p>"
    html += table(["Setting","Timing source","Mean tokens","Mean chunks","Repeated text","Median ms","P95 ms"],
        ([r["label"],"Phase 6" if r["origin"]=="phase6" else "Phase 6.1",round(float(r["tokens"])),
          round(float(r["chunks"]),2),pct(r["repeated"]),round(float(r["p50"])),round(float(r["p95"]))] for r in rows))
    html += "<h2>Changes against each reference</h2><p>Paired differences in percentage points. Intervals spanning zero leave the direction uncertain.</p>"
    for ref in ("448/0","256/32"):
        pairs = [r for r in read("paired") if r["group"]==group and r["reference"]==ref]
        html += f"<details><summary>Compared with {ref}</summary>"
        html += table(["Setting","Change","95% low","95% high","Better","Tied","Worse"],
                      ([r["label"]]+[f"{100*float(r[k]):+.2f}" for k in ("gain","lower","upper")]+
                       [r["better"],r["equal"],r["worse"]] for r in pairs))+"</details>"
    grid = {}
    for q in read("questions"):
        if not q["coverage"] or (q["source"]=="boundary")!=boundary:
            continue
        if group=="beyond_pilot50" and q["pilot"]=="True":
            continue
        if group.startswith("break_") and group[6:]!=q["anchor"]:
            continue
        text = q["id"]+" · "+q["question"]
        if boundary:
            text += " ("+q["anchor"]+" break)"
        grid.setdefault(escape(text),{})[q["label"]] = float(q["coverage"])
    assert len(grid)==int(n)
    def heat(v):
        return f'<span style="background:hsl({round(155*v)} 58% 90%)">{v:.1%}</span>'
    html += "<h2>Coverage by question</h2><p>Largest differences first. Each column uses the same evidence labels.</p>"
    html += table(["Question"]+labels,([text]+[heat(v[k]) for k in labels] for text,v in
                  sorted(grid.items(),key=lambda p:min(p[1].values())-max(p[1].values()))))
    return html+"</section>"


def build():
    tabs = [("development70","All 70"),("beyond_pilot50","Beyond pilot 50"),("boundary12","Boundary 12"),
            ("break_448/0","448/0 breaks"),("break_256/32","256/32 breaks")]
    page = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Phase 6.1 · Small overlaps</title><style>
body{font:15px/1.5 system-ui;background:#f3f6fb;color:#172f47;max-width:1130px;margin:3% auto;padding:0 3%}
b{font-size:13px;letter-spacing:2px;color:#117268}h1{font-size:clamp(30px,5vw,46px);margin:0;letter-spacing:-.04em}
h2{margin:22px 0 4px}p{color:#52657a;margin:3px 0 15px}
article,aside,details{background:white;border:1px solid #dae4ed;border-radius:12px;overflow:auto;margin:10px 0}
aside{padding:16px;background:#d9f3ed}strong,summary{color:#086859}summary,label{cursor:pointer;font-weight:600;padding:10px 14px}
table{border-collapse:collapse;width:100%;text-align:right;font-size:14px;font-variant-numeric:tabular-nums}
th,td{padding:11px;border-bottom:1px solid #e9eff4;white-space:nowrap}td:first-child,th:first-child{text-align:left;white-space:normal;min-width:85px}
th,tr:hover{background:#e8eff7}span{padding:3px 5px;border-radius:5px}label{display:inline-block;border-radius:10px}
input{opacity:0;position:absolute}input:checked+label{background:#143852;color:white}input:focus-visible+label{outline:3px solid orange}
section{display:none}
"""
    page += ",".join(f"#tab{i}:checked~#panel{i}" for i in range(len(tabs)))+"{display:block}</style><body>"
    page += "<b>ENTERPRISE RAG · PHASE 6.1</b><h1>Small overlaps</h1><p>30 Qdrant candidates · FlashRank top 10 · 2,400 tokens · 11 documents</p>"
    for i,(_,title) in enumerate(tabs):
        checked = " checked" if i==0 else ""
        page += f'<input type="radio" name="g" id="tab{i}"{checked}><label for="tab{i}">{title}</label>'
    page += "".join(section(g,i) for i,(g,_) in enumerate(tabs))
    (OUT/"report.html").write_text(page+"</body></html>",encoding="utf8")


if __name__=="__main__":
    build()
