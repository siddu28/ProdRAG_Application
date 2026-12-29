"""Build a reproducible report from Phase 6 results."""
from pathlib import Path
import json

p=Path(__file__).parent/"results"/"final"
s=json.loads((p/"summary.json").read_bytes())
r=s["results"]
methods={"dense":"Dense + FlashRank", "hybrid":"Hybrid RRF", "selective":"Hybrid + selective MiniLM"}
def table(fields, pct=False, digits=4):
    result=""
    for k,label in methods.items():
        values=[]
        for path in fields:
            value=r[k]
            for field in path.split("."):
                value=value[field]
            values.append(f"{value:.2%}" if pct else f"{value:.{digits}f}")
        result+="| "+label+" | "+" | ".join(values)+" |\n"
    return result

report=f"""# Phase 6 / Held-out hybrid retrieval evaluation

**Recommendation.** Keep the Phase 5 local trial on native RRF with reranking off. Preserve dense + FlashRank for rollback. MiniLM remains configurable. Revisit it if better hardware or a broader end-to-end experiment shows enough benefit.

## Frozen comparison

Phase 6 used all 30 test questions held out from hybrid tuning. This split had already been used in the earlier chunking study. We checked the prior test hash and all dense packed contexts against that archive. This is a matched engineering comparison on a known corpus, with limited evidence for generalization.

Both evaluation collections contain the same 348 chunks from 11 documents. The live app has a separate collection. Queries were submitted verbatim. Dense retrieves 30 candidates and reranks with FlashRank. Native hybrid takes up to 30 from each branch and uses Qdrant RRF. Selective MiniLM reuses that same fused order and reranks its first 20 on branch disagreement. We evaluated the first ten with a 2,400 BGE-token budget. The trials excluded the chat router, memory, cache, query rewriting, passage filters and live answer guardrails. No live service configuration was changed.

## Ranked retrieval on 27 answerable questions

| Method | Recall@5 | Recall@10 | Precision@10 | Hit@10 |
|---|---:|---:|---:|---:|
{table(["recall5","recall","precision","hit"], True)}
| Method | MRR@10 | nDCG@10 | Packed coverage | Complete evidence |
|---|---:|---:|---:|---:|
{table(["mrr","ndcg","coverage","complete"])}
Q009 asked which workload runs one log forwarder on every matching node. Q044 asked for a five-minute wait command for a named Job. Dense missed the labeled chunks on both. Hybrid found all relevant chunks on Q009 and one of two on Q044. Those two queries account for the full Recall@10 gain. A label miss does not imply that the generated answer was wrong. Similar wording elsewhere may support the same answer.

## RAGAS ID metrics after packing

| Method | Context precision by ID | Context recall by ID |
|---|---:|---:|
{table(["id_precision","id_recall"],True)}
A relevant chunk covers at least 20% of a labeled evidence span. For ID-based scoring the visible portion after clipping must still meet the threshold. RAGAS ID scores were checked against direct set counts. Precision@10 always divides by ten, whereas packed ID precision divides by the actual number of passages. Coverage counts the union of gold span characters present.

## Generation and judging

We selected Q009, Q014, Q027, Q053, Q061 and Q072 across six topics for the smaller judge sample. The negative cases were Q092, Q096 and Q097. The frozen answer prompt and dense answers are from the earlier chunking evaluation. Generation uses Groq openai/gpt-oss-20b and judging uses openai/gpt-oss-120b, with local BGE for embedding-based score components. We reuse identical prompts by hash. This controls input variation but archived and new calls are from different dates.

The comparison below includes only questions with all four judge scores under all three methods. Matched IDs are {s["matched_ids"]}. Any missing judges are excluded, never filled with zeros.

| Method | Faithfulness | Correctness | LLM context recall | Relevancy |
|---|---:|---:|---:|---:|
{table(["ragas.faithfulness","ragas.correctness","ragas.context_recall","ragas.relevancy"])}
These scores describe a small sample. ID-based precision above uses the full answerable set. No separate per-passage LLM precision run was requested from the judge.

## Negative controls

Manual review checked whether each response invented the requested measurement. The archived dense baseline and hybrid each declined on all three. Selective MiniLM declined on two. For Q097, its evidence led to a raw draft claiming a 1.5% PostgreSQL slowdown. The supplied passages contained no such measurement. The current deterministic output check flagged a missing source on that draft. This check alone cannot establish what the full live pipeline would have returned.

## Latency and usage

| Method | Mean retrieval ms | Median ms | p95 ms |
|---|---:|---:|---:|
{table(["retrieval_ms.mean","retrieval_ms.p50","retrieval_ms.p95"],digits=1)}
All 30 queries count toward timings. The selective route triggered on {s["reranked"]}/30. It includes branch-leader checks. Measurements are one warm local run with shared fusion results. Variability across runs means that absolute timings should be interpreted cautiously.

| Method | Mean input tokens | Mean output tokens | Mean generation ms | Mean retrieval + generation ms |
|---|---:|---:|---:|---:|
{table(["usage.input_tokens","usage.output_tokens","usage.generation_ms","usage.total_ms"],digits=1)}
These are nine cases per method, with shared calls counted in each applicable method. The last column adds component timings. It is not a live HTTP or Streamlit response benchmark. Rate-limit cooldowns are excluded. Newly recorded successful calls used {s["answers"]["tokens"]:,} generation tokens across {s["answers"]["new"]} answers and {s["judge_calls"]["tokens"]:,} judge tokens across {s["judge_calls"]["new"]} judge calls.

## Reproduction

Run the following modules from the repository root in the local environment. Generation and judging contact Groq using the configured credentials and consume quota. Existing files checkpoint successful work.

```powershell
python -m evals.hybrid.final
python -m evals.hybrid.final_answers
python -m evals.hybrid.final_answers --judge
python -m evals.hybrid.audit_final
python -m evals.hybrid.final_report
python -m evals.hybrid.final_document
```

[Metrics CSV](results/final/metrics.csv) / [Summary](results/final/summary.json) / [Retrieval records](results/final/retrieved.json) / [Negative controls](results/final/controls.json)
"""
(p.parents[1]/"phase6.md").write_text(report,encoding="utf8")

