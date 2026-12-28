"""Held-out results from locked rankings and valid answer checkpoints only."""
import csv
from html import escape
import json
from statistics import mean, median

from evals.answers.check import JUDGE
from evals.answers.report import table,CORE
from evals.heldout.generate import OUT,frozen,load,signature


def records():
    _,inputs = frozen()
    inputs = {s["id"]:s for s in inputs}
    answers = load("answers.jsonl",OUT)
    assert len(answers)==len({a["id"] for a in answers})
    assert all(signature(inputs[a["id"]])==a["input_hash"] for a in answers)
    answers = {a["id"]:a for a in answers}
    scores = {(s["key"],s["metric"]):s["value"] for s in load("scores.jsonl",OUT) if s["judge"]==JUDGE}
    reviews = {r["key"]:r for r in load("reviews.jsonl",OUT)}
    with (OUT/"context.csv").open(encoding="utf8") as f:
        contexts = list(csv.DictReader(f))
    rows = []
    for c in contexts:
        i = int(c["id"])
        s = inputs[i]
        a = answers.get(i,{})
        key = a.get("key")
        review = reviews.get(key,{})
        rows.append(dict(id=i,domain=c["domain"],category=c["category"],answerable=s["answerable"],
                         question=s["question"],reference=s["reference"],
                         answer="\n".join(line.rstrip() for line in a.get("answer","").splitlines()),
                         abstained=review.get("abstained",""),core_present=review.get("core_present",""),
                         review=review.get("reason",""),
                         **{k:scores.get((key,k),"") for k in CORE},
                         **{k:float(c[k]) if c[k] else "" for k in ("precision","recall","coverage","complete",
                            "vector_coverage","top10_coverage","retrieval_ms")},
                         input_tokens=a.get("input_tokens",""),output_tokens=a.get("output_tokens",""),
                         generation_ms=a.get("ms","")))
    return rows


def write_csv(name,rows):
    with (OUT/name).open("w",encoding="utf8",newline="") as f:
        writer = csv.DictWriter(f,fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def fmt(x):
    return "—" if x=="" else f"{x:.3f}"


def build():
    rows = records()
    write_csv("answers.csv",rows)
    supported = [r for r in rows if r["answerable"]]
    unsupported = [r for r in rows if not r["answerable"]]
    generated = [r for r in rows if r["answer"]]
    reviewed = [r for r in unsupported if r["abstained"]!=""]
    judged = [r for r in supported if all(r[k]!="" for k in CORE)]
    stats = []
    for key in ("precision","recall","vector_coverage","top10_coverage","coverage","complete",*CORE,
                "abstained","input_tokens","output_tokens","retrieval_ms","generation_ms"):
        valid = [r for r in rows if r[key]!=""]
        values = [r[key] for r in valid]
        stats.append(dict(metric=key,n=len(valid),mean=mean(values) if values else "",
                          median=median(values) if values else "",ids=" ".join(str(r["id"]) for r in valid)))
    write_csv("metrics.csv",stats)
    metrics = {s["metric"]:s for s in stats}
    total = sum(int(r["complete"]) for r in supported)
    page = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Phase 8 · Held-out evaluation</title><style>
body{font:15px/1.55 system-ui;color:#172f46;background:#f3f6fa;max-width:1140px;margin:3% auto;padding:0 3%;font-variant-numeric:tabular-nums}
header{background:#102e47;color:white;padding:22px;border-radius:16px}header b{color:#8ae4cd;letter-spacing:2px}
h1{font-size:36px;margin:2px 0;letter-spacing:-.04em}h2{margin:24px 0 4px}p{color:#506278;margin:5px 0 12px}
article,details{overflow:auto;background:white;border-radius:12px;padding:14px;margin:10px 0}
table{width:100%;border-collapse:collapse;text-align:right;white-space:nowrap}
td,th{padding:10px;border-bottom:1px solid #e7edf6}th{background:#e7eef7}td:first-child,th:first-child{text-align:left}
summary{cursor:pointer;color:#09685f;font-weight:bold}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:15px/1.6 system-ui}
aside{padding:12px;background:#daf3ed;margin:14px 0;border-radius:10px}a{color:#06685d}
</style><body><header><b>ENTERPRISE RAG · PHASE 08</b><h1>Held-out evaluation</h1>
256 tokens · 32 target overlap · 30 Qdrant candidates · FlashRank top 10 · 2,400-token cap</header>"""
    page += f"<aside>Answers {len(generated)}/30 · Complete evidence {total}/27 · Fully judged {len(judged)}/27 · Abstentions {sum(r['abstained'] for r in reviewed)}/{len(reviewed)} reviewed</aside>"
    page += '<p><a href="answers.csv">Question details</a> · <a href="metrics.csv">Metrics and scored IDs</a></p>'
    page += "<h2>Evidence retrieval</h2><p>Mean coverage measures annotated text reaching each stage. ID precision and recall use the Phase 7 chunk relevance threshold. All 27 answerable questions are included.</p>"
    page += table(["Vector @30","Reranked @10","Packed coverage","ID precision","ID recall"],
                  [[f"{metrics[k]['mean']:.2%}" for k in ("vector_coverage","top10_coverage","coverage","precision","recall")]])
    page += "<h2>RAGAS answer quality</h2><p>Each row shows its own sample count. Missing scores remain blank in the CSV. The judge processes questions in document rotation.</p>"
    page += table(["Metric","Scored","Mean","Median"],([k.replace("_"," ").title(),str(metrics[k]["n"])+" / 27",fmt(metrics[k]["mean"]),fmt(metrics[k]["median"])] for k in CORE))
    if len(judged)<27:
        page += "<p>Scoring is incomplete. Treat these values as provisional.</p>"
    checked = [r for r in supported if r["core_present"]!=""]
    page += f"<h2>Reference check</h2><p>Core reference information appeared in {sum(r['core_present'] for r in checked)} of {len(checked)} answers reviewed by the assistant. This check covers the requested facts only. It does not establish that every extra claim or citation was supported. Expand each answer for review notes.</p>"
    page += "<h2>Retrieval misses</h2>"
    for r in supported:
        if not r["complete"]:
            page += f'<article><b>Q{r["id"]} · {escape(r["question"])}</b><p>Vector {r["vector_coverage"]:.1%} · Reranked {r["top10_coverage"]:.1%} · Packed {r["coverage"]:.1%}</p></article>'
    if generated:
        page += "<h2>Cost and timing</h2><p>Token counts cover successful Groq answers. Stage timings exclude rate-limit waits, judge calls and app orchestration.</p>"
        page += table(["Mean input","Mean output","Median search + reranking (ms)","Median generation (ms)"],
                      [[round(metrics[k]["mean"]) for k in ("input_tokens","output_tokens")]+
                       [round(metrics[k]["median"]) for k in ("retrieval_ms","generation_ms")]])
    page += "<h2>Inspect answers</h2><p>Expand a question to compare its reference, response and individual scores. Dashes mean pending or inapplicable.</p>"
    for r in rows:
        status = "Unsupported" if not r["answerable"] else f'{r["coverage"]:.0%} evidence'
        page += f'<details><summary>Q{r["id"]} · {status} · {escape(r["question"])}</summary>'
        page += f'<p>Reference · {escape(r["reference"])}</p><pre>{escape(r["answer"]) or "Pending"}</pre>'
        if r["answerable"]:
            page += table(["Faithfulness","Correctness","Relevancy","Context recall"],[[fmt(r[k]) for k in CORE]])
        page += f'<p>{escape(r["review"])}</p></details>'
    (OUT/"report.html").write_text(page+"</body></html>",encoding="utf8")


if __name__=="__main__":
    build()
