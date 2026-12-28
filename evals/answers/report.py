"""Summarize only measured values. Missing scores stay empty."""
import csv
from html import escape
import json
from evals.answers.reduced import select,active_answers,sample,IDS,LABELS
from statistics import mean, median
from evals.answers.generate import OUT,load,signature
from evals.answers.check import JUDGE

METRICS = ("faithfulness","correctness","relevancy","context_recall","context_precision")
CORE = METRICS[:4]


def matched(rows,labels,require_scores):
    """Use identical question IDs for each configuration even mid-run."""
    eligible = [r for r in rows if not require_scores or
                (r["answerable"] and all(r[k]!="" for k in CORE))]
    ids = set.intersection(*[{r["id"] for r in eligible if r["label"]==label} for label in labels])
    return {label:[r for r in eligible if r["label"]==label and r["id"] in ids] for label in labels}


def summarize(rows,labels):
    scores = matched(rows,labels,True)
    costs = matched(rows,labels,False)
    result = []
    for label in labels:
        a,b = scores[label],costs[label]
        result.append(dict(label=label,scored_questions=len(a),
            **{k:round(mean(r[k] for r in a),6) if a else "" for k in CORE},
            generated_questions=len(b),
            **{k:round(mean(r[k] for r in b),1) if b else "" for k in ("input_tokens","output_tokens")},
            median_generation_ms=round(median(r["generation_ms"] for r in b),1) if b else ""))
    return result


def metric_summary(rows,labels):
    result = []
    for metric in CORE:
        eligible = [r for r in rows if r["answerable"] and r[metric]!=""]
        common = matched(eligible,labels,False)
        ids = sorted(r["id"] for r in common[labels[0]])
        if ids:
            result.append(dict(metric=metric,n=len(ids),ids=" ".join(map(str,ids)),
                **{label:round(mean(r[metric] for r in common[label]),6) for label in labels}))
    return result


def differences(rows, labels):
    """Compare each metric only on questions shared by both settings."""
    import numpy as np
    left, right = labels
    for metric in CORE:
        values = {(r["id"],r["label"]):r[metric] for r in rows
                  if r["answerable"] and r[metric]!=""}
        ids = sorted(i for i,k in values if k==left and (i,right) in values)
        if not ids:
            continue
        delta = np.array([values[i,left]-values[i,right] for i in ids])
        samples = np.random.default_rng(2026).choice(delta,size=(10000,len(ids)))
        low,high = np.percentile(samples.mean(axis=1),[2.5,97.5])
        yield dict(metric=metric,n=len(ids),difference=round(float(delta.mean()),6),
                   lower=round(float(low),6),upper=round(float(high),6),
                   left_wins=int(sum(delta>0)),ties=int(sum(delta==0)),right_wins=int(sum(delta<0)))


def table(headers,rows):
    head = "".join(f"<th>{x}</th>" for x in headers)
    body = "".join("<tr>"+"".join(f"<td>{x}</td>" for x in row)+"</tr>" for row in rows)
    return f"<article><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></article>"


def build():
    target = OUT/"reduced"
    target.mkdir(exist_ok=True)
    inputs = {signature(s):s for s in select(json.loads((OUT/"inputs.json").read_bytes()))}
    with (target/"sample.csv").open("w",encoding="utf8",newline="") as f:
        writer = csv.DictWriter(f,fieldnames=["id","domain","category","answerable","question"],extrasaction="ignore")
        writer.writeheader()
        writer.writerows(sample())
    with (OUT/"context.csv").open(encoding="utf8") as f:
        contexts = [r for r in csv.DictReader(f) if int(r["id"]) in IDS and r["label"] in LABELS]
    assert len(contexts)==36
    with (target/"context.csv").open("w",encoding="utf8",newline="") as f:
        writer = csv.DictWriter(f,fieldnames=list(contexts[0]))
        writer.writeheader()
        writer.writerows(contexts)
    scores = {(r["key"],r["metric"]):r["value"] for r in load("scores.jsonl") if r["judge"]==JUDGE}
    reviews = {r["key"]:r for r in load("reviews.jsonl")}
    rows = []
    for a in active_answers(inputs,load("answers.jsonl")):
        s = inputs[a["input_hash"]]
        assert s["id"]==a["id"] and s["label"]==a["label"]
        metrics = {k:scores.get((a["key"],k),"") for k in METRICS}
        review = reviews.get(a["key"],{})
        rows.append(dict(label=s["label"],id=s["id"],answerable=s["answerable"],**metrics,
                         abstained=review.get("abstained",""),input_tokens=a["input_tokens"],
                         output_tokens=a["output_tokens"],generation_ms=a["ms"],
                         estimated_retrieval_and_generation_ms=round(s["retrieval_ms"]+a["ms"],1),
                         question=s["question"],reference=s["reference"],
                         answer="\n".join(line.rstrip() for line in a["answer"].splitlines())))
    assert len({(r["label"],r["id"]) for r in rows})==len(rows)
    labels = LABELS
    rows.sort(key=lambda r:(r["id"],labels.index(r["label"])))
    summary = summarize(rows,labels)
    by_metric = metric_summary(rows,labels)
    paired = list(differences(rows,labels))
    with (target/"paired.csv").open("w",encoding="utf8",newline="") as f:
        writer = csv.DictWriter(f,fieldnames=["metric","n","difference","lower","upper","left_wins","ties","right_wins"])
        writer.writeheader()
        writer.writerows(paired)
    with (target/"metrics.csv").open("w",encoding="utf8",newline="") as f:
        writer = csv.DictWriter(f,fieldnames=["metric","n","ids",*labels])
        writer.writeheader()
        writer.writerows(by_metric)
    with (target/"matched.csv").open("w",encoding="utf8",newline="") as f:
        w = csv.DictWriter(f,fieldnames=list(summary[0]))
        w.writeheader()
        w.writerows(summary)
    with (target/"answers.csv").open("w",encoding="utf8",newline="") as f:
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
<body><b>ENTERPRISE RAG &nbsp; / &nbsp; PHASE 07</b><h1>Answer evaluation ? 20 questions</h1>"""
    page += f"<p>{len(rows)} of {len(inputs)} development answers generated · 30 held-out questions reserved</p>"
    complete = sum(all(r[k]!="" for k in CORE) for r in rows)
    page += f'<p>{complete} of 36 answerable responses have all four judge scores.</p>'
    if complete==36:
        page += "<p>Compare the paired intervals before interpreting small differences. This development sample was deliberately selected and includes some questions seen in earlier rounds.</p>"
    reviewed = [r for r in rows if not r["answerable"] and r["abstained"]!=""]
    page += f'<p>Unsupported cases reviewed ? {len(reviewed)}/4 ? Correct abstentions ? {sum(r["abstained"] for r in reviewed)}</p>'
    page += '<p><a href="sample.csv">Selected questions</a> ? <a href="answers.csv">Answer data</a> ? <a href="context.csv">Retrieval data</a></p>'
    page += "<h2>Results by metric</h2><p>Each row includes every question with that metric available across both settings. Sample sizes can differ between rows.</p>"
    page += table(["Metric","Questions","IDs",*labels],
                  ([r["metric"],r["n"],r["ids"]]+[f"{r[k]:.3f}" for k in labels] for r in by_metric))
    page += "<h2>Paired differences</h2><p>448/16 minus 256/32. Exploratory 95% intervals use 10,000 resamples of the same question pairs. Small samples and repeated source documents limit generalization.</p>"
    page += table(["Metric","Questions","Difference","95% low","95% high","448/16 wins","Ties","256/32 wins"],(
        [r["metric"],r["n"]]+[f"{r[k]:+.3f}" for k in ("difference","lower","upper")]+
        [r["left_wins"],r["ties"],r["right_wins"]] for r in paired))
    page += "<h2>Matched answer scores</h2><p>These averages include only the same fully scored questions across both settings. Missing scores stay out of the averages.</p>"
    page += table(["Setting","Questions","Faithfulness","Correctness","Relevancy","Context recall"],
                  ([r["label"],r["scored_questions"]]+[f"{r[k]:.3f}" if r[k]!="" else "—" for k in CORE] for r in summary))
    page += "<h2>Generation cost</h2><p>Mean tokens and median generation time for questions answered by every setting. Rate-limit waits are excluded.</p>"
    page += table(["Setting","Questions","Input tokens","Output tokens","Median ms"],(
        [r["label"],r["generated_questions"],r["input_tokens"],r["output_tokens"],r["median_generation_ms"]] for r in summary))
    page += "<h2>Retrieval across the reduced sample</h2><p>RAGAS ID metrics compare delivered chunk IDs with annotated evidence. Coverage measures the share of annotated text recovered.</p>"
    leaders = []
    for label in dict.fromkeys(r["label"] for r in contexts):
        subset = [r for r in contexts if r["label"]==label]
        leaders.append([label,len(subset)]+[f"{mean(float(r[k]) for r in subset):.2%}" for k in ("precision","recall","coverage")])
    page += table(["Setting","Scored","ID precision","ID recall","Coverage"],leaders)
    page += "<h2>Groq answers</h2><p>Only answerable cases receive RAGAS answer scores. Dashes indicate unmeasured or inapplicable metrics. Timing covers generation only.</p>"
    page += table(["Setting","ID","Faithfulness","Correctness","Relevancy","Context recall","Abstained","Input","Output","ms"],
        ([r["label"],r["id"]]+[f"{r[k]:.3f}" if r[k]!="" else "—" for k in CORE]+
         [str(r["abstained"]) or "—",r["input_tokens"],r["output_tokens"],round(r["generation_ms"])] for r in rows))
    coverage = {(int(c["id"]),c["label"]):float(c["coverage"]) for c in contexts}
    flags = [r for r in rows if r["context_recall"]==1 and coverage.get((r["id"],r["label"]))==0]
    if flags:
        page += "<h2>Check the source evidence</h2><p>The judge inferred full support although no annotated text reached the prompt. Inspect these cases before interpreting the recall averages.</p>"
        page += table(["ID","Setting","Question"],([r["id"],r["label"],escape(r["question"])] for r in flags))
    notes = [(r,reviews[r["key"]]["note"]) for r in active_answers(inputs,load("answers.jsonl"))
             if reviews.get(r["key"],{}).get("note")]
    if notes:
        page += "<h2>Review notes</h2><p>Raw judge scores are preserved in all tables.</p>"
        for r,note in notes:
            page += f'<article><b>Q{r["id"]} · {r["label"]}</b><p>{escape(note)}</p></article>'
    page += "<h2>Review responses by question</h2>"
    for i in sorted({r["id"] for r in rows}):
        group = [r for r in rows if r["id"]==i]
        page += f'<details><summary>Q{i} · {escape(group[0]["question"])}</summary><p>Reference · {escape(group[0]["reference"])}</p>'
        for r in group:
            page += f'<b>{r["label"]}</b><pre>{escape(r["answer"])}</pre>'
        page += "</details>"
    (target/"report.html").write_text(page+"</body></html>",encoding="utf8")


if __name__=="__main__":
    build()
