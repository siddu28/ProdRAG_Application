"""Offline review of the pilot, with no external scripts or document requests."""
from html import escape
import json
from evals.baseline.score import OUT, PILOT, score, passages, read_corpus


def pct(x):
    return f"{100*x:.1f}%"


def report():
    agg, costs, rows, candidates = score()
    raw = json.loads((OUT/"run.json").read_bytes())
    samples = {s["id"]:s for s in map(json.loads,PILOT.read_bytes().splitlines())}
    corpus = passages(*read_corpus())
    html = ["""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Retrieval baseline | Pilot</title>
<style>
*{box-sizing:border-box}body{margin:auto;max-width:1120px;padding:28px;background:#f5f6f3;color:#153544;font:16px/1.5 system-ui}
h1,h2,p{margin:0 0 12px}h1{font-size:clamp(28px,5vw,48px);letter-spacing:-1.6px;line-height:1.1}h2{margin-top:32px;letter-spacing:-.5px}
header{background:#12394b;color:white;border-radius:14px;padding:30px}header small{color:#91e3cf;font-weight:700;letter-spacing:2px}
section,details,article{background:white;border:1px solid #d7e1df;border-radius:10px;padding:16px;margin:9px 0;overflow:auto}
table{border-collapse:collapse;width:100%;white-space:nowrap;font-size:14px;font-variant-numeric:tabular-nums}
td,th{text-align:right;padding:9px;border-bottom:1px solid #e4e9e8}td:first-child,th:first-child{text-align:left}
th{color:#476572}tr.hot{background:#daf3ec;font-weight:650}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(198px,1fr));gap:10px}
strong{display:block;font-size:23px;color:#076957}summary{cursor:pointer;font-weight:600}
summary span{display:inline-block;width:4em;color:#537680}small{font-size:13px}
select{font:inherit;padding:6px;border:1px solid #839ca7;border-radius:6px}mark{background:#ffe59c}
pre{white-space:pre-wrap;overflow-wrap:anywhere;font:14px/1.55 system-ui}
details details{background:#f7f9fa}label{display:inline-block;margin:4px 15px 6px 0}
.meter{height:9px;background:#e7edeb;margin:5px 0;border-radius:4px;overflow:hidden}
.meter div{height:100%;background:#138675}.meter.raw div{background:#406787}
</style>
<header><small>ENTERPRISE RAG &nbsp; / &nbsp; PILOT 01</small><h1>Retrieval baseline</h1>
11 documents · 330 chunks · 20 questions<br>1,000 characters · 120 overlap · BGE small · Qdrant top 15 · FlashRank top 5</header>
<h2>What changed at the same cutoff?</h2><div class="cards">"""]
    v,r = [x for x in agg if x["k"]==5]
    for key,label in [("recall","Chunk recall"),("hit","Hit rate"),("evidence_coverage","Evidence coverage"),("complete","Full evidence")]:
        html.append(f'<article>{label}<strong>{pct(v[key])} → {pct(r[key])}</strong>'
                    f'<div class="meter raw"><div style="width:{100*v[key]}%"></div></div>'
                    f'<div class="meter"><div style="width:{100*r[key]}%"></div></div></article>')
    html.append('</div><p>Blue shows vector search. Green shows reranking. Averages cover 18 answerable questions.</p>')
    def table(headers, body):
        return '<section><table><tr>'+''.join(f'<th>{h}</th>' for h in headers)+'</tr>'+''.join(
            ('<tr class="hot">' if cells[1]==5 else '<tr>')+''.join(f'<td>{v}</td>' for v in cells)+'</tr>'
            for cells in body)+'</table></section>'
    html.append(table(["Stage","K","Recall","Precision","Hit","MRR","nDCG","Coverage","Full evidence"],
        [[x["stage"],x["k"],pct(x["recall"]),pct(x["precision"]),pct(x["hit"]),f'{x["mrr"]:.3f}',f'{x["ndcg"]:.3f}',pct(x["evidence_coverage"]),pct(x["complete"])] for x in agg]))
    html.append("""<p>Relevance requires at least 20% of one annotated span in the right file. Coverage measures the fraction of non-whitespace characters recovered per span, counting overlaps once. Full evidence requires every span. Unlabeled alternatives may also be useful.</p>
<h2>Warm performance</h2><p>20 sequential queries. Times in milliseconds. Context counts use the local BGE tokenizer without truncation.</p>""")
    html.append(table(["Metric","Mean","P50","P95"],[list(x.values()) for x in costs]))
    html.append("""<h2>Inspect individual questions</h2>
<p>Expand a question to compare results. Gold highlights mark overlap with an annotated passage. The two unsupported questions have no relevance labels.</p>
<label>Show <select id="filter"><option value="all">All questions</option><option value="lost">Coverage fell</option><option value="gain">Coverage rose</option><option value="partial">Incomplete final evidence</option><option value="unsupported">Unanswerable</option></select></label>
<label>Source <select id="source"><option value="all">All documents</option>""")
    html.extend(f"<option>{name}</option>" for name in sorted({x["document"] for x in rows}))
    html.append('</select></label>')
    for row in rows:
        i=row["id"]
        s=samples[i]
        tags=[]
        if row["answerable"]:
            a,b = row["vector5_evidence_coverage"],row["reranked5_evidence_coverage"]
            if a!=b:
                tags.append("gain" if b>a else "lost")
            if b<1:
                tags.append("partial")
            msg=f'Coverage at 5: {pct(a)} → {pct(b)}. First relevant rank: {row["vector_first"] or "–"} → {row["reranked_first"] or "–"}.'
        else:
            tags.append("unsupported")
            msg="Unanswerable. No generation or refusal test."
        html.append(f'<details class="question" data-tags="{" ".join(tags)}" data-doc="{row["document"]}">'
                    f'<summary><span>Q{i:03}</span>{escape(s["question"])}</summary>'
                    f'<p>{msg}</p><p>Reference — {escape(s["reference"])}</p>')
        for e,context in zip(s["evidence"],s["relevant_contexts"]):
            html.append(f'<details><summary>Evidence · {e["document"]} · lines {e["lines"][0]}–{e["lines"][1]}</summary><pre>{escape(context)}</pre></details>')
        for c in candidates:
            if c["id"]!=i:
                continue
            p=corpus[c["chunk"]]
            lo,hi=p["start"],p["end"]
            spans=sorted((max(lo,e["start"])-lo,min(hi,e["end"])-lo) for e in s["evidence"]
                         if e["document"]==p["document"] and e["start"]<hi and e["end"]>lo)
            text=""
            last=0
            for a,b in spans:
                text+=escape(p["text"][last:a])+"<mark>"+escape(p["text"][a:b])+"</mark>"
                last=b
            text+=escape(p["text"][last:])
            html.append(f'<details><summary>Vector {c["vector_rank"]} → Final {c["final_rank"] or "–"} · {p["document"]} · #{c["chunk"]}'
                        f'{" · relevant" if c["relevant"] else ""}</summary><pre>{text}</pre></details>')
        html.append('</details>')
    html.append("""<script>
const select = document.querySelector('#filter'), source = document.querySelector('#source');
function update(){
 document.querySelectorAll('.question').forEach(el=>{
   el.hidden=(select.value!=='all' && !el.dataset.tags.split(' ').includes(select.value)) ||
             (source.value!=='all' && el.dataset.doc!==source.value);
 });
}
select.onchange=source.onchange=update;
</script></html>""")
    (OUT/"report.html").write_bytes("\n".join(html).encode())


if __name__=="__main__":
    report()
