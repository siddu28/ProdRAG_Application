# Phase 6 / Held-out hybrid retrieval evaluation

**Recommendation.** Keep the Phase 5 local trial on native RRF with reranking off. Preserve dense + FlashRank for rollback. MiniLM remains configurable. Revisit it if better hardware or a broader end-to-end experiment shows enough benefit.

## Frozen comparison

Phase 6 used all 30 test questions held out from hybrid tuning. This split had already been used in the earlier chunking study. We checked the prior test hash and all dense packed contexts against that archive. This is a matched engineering comparison on a known corpus, with limited evidence for generalization.

Both evaluation collections contain the same 348 chunks from 11 documents. The live app has a separate collection. Queries were submitted verbatim. Dense retrieves 30 candidates and reranks with FlashRank. Native hybrid takes up to 30 from each branch and uses Qdrant RRF. Selective MiniLM reuses that same fused order and reranks its first 20 on branch disagreement. We evaluated the first ten with a 2,400 BGE-token budget. The trials excluded the chat router, memory, cache, query rewriting, passage filters and live answer guardrails. No live service configuration was changed.

## Ranked retrieval on 27 answerable questions

| Method | Recall@5 | Recall@10 | Precision@10 | Hit@10 |
|---|---:|---:|---:|---:|
| Dense + FlashRank | 87.04% | 90.74% | 12.96% | 92.59% |
| Hybrid RRF | 94.44% | 96.30% | 13.70% | 100.00% |
| Hybrid + selective MiniLM | 88.89% | 96.30% | 13.70% | 100.00% |

| Method | MRR@10 | nDCG@10 | Packed coverage | Complete evidence |
|---|---:|---:|---:|---:|
| Dense + FlashRank | 0.7759 | 0.7902 | 0.9259 | 0.9259 |
| Hybrid RRF | 0.8778 | 0.8790 | 0.9936 | 0.9630 |
| Hybrid + selective MiniLM | 0.7973 | 0.8276 | 0.9936 | 0.9630 |

Q009 asked which workload runs one log forwarder on every matching node. Q044 asked for a five-minute wait command for a named Job. Dense missed the labeled chunks on both. Hybrid found all relevant chunks on Q009 and one of two on Q044. Those two queries account for the full Recall@10 gain. A label miss does not imply that the generated answer was wrong. Similar wording elsewhere may support the same answer.

## RAGAS ID metrics after packing

| Method | Context precision by ID | Context recall by ID |
|---|---:|---:|
| Dense + FlashRank | 13.09% | 90.74% |
| Hybrid RRF | 13.83% | 96.30% |
| Hybrid + selective MiniLM | 13.83% | 96.30% |

A relevant chunk covers at least 20% of a labeled evidence span. For ID-based scoring the visible portion after clipping must still meet the threshold. RAGAS ID scores were checked against direct set counts. Precision@10 always divides by ten, whereas packed ID precision divides by the actual number of passages. Coverage counts the union of gold span characters present.

## Generation and judging

We selected Q009, Q014, Q027, Q053, Q061 and Q072 across six topics for the smaller judge sample. The negative cases were Q092, Q096 and Q097. The frozen answer prompt and dense answers are from the earlier chunking evaluation. Generation uses Groq openai/gpt-oss-20b and judging uses openai/gpt-oss-120b, with local BGE for embedding-based score components. We reuse identical prompts by hash. This controls input variation but archived and new calls are from different dates.

The comparison below includes only questions with all four judge scores under all three methods. Matched IDs are [9, 14, 27, 53, 61, 72]. Any missing judges are excluded, never filled with zeros.

| Method | Faithfulness | Correctness | LLM context recall | Relevancy |
|---|---:|---:|---:|---:|
| Dense + FlashRank | 0.7556 | 0.6585 | 0.8333 | 0.9238 |
| Hybrid RRF | 0.8626 | 0.6748 | 1.0000 | 0.9227 |
| Hybrid + selective MiniLM | 0.7509 | 0.6027 | 1.0000 | 0.9077 |

These scores describe a small sample. ID-based precision above uses the full answerable set. No separate per-passage LLM precision run was requested from the judge.

## Negative controls

Manual review checked whether each response invented the requested measurement. The archived dense baseline and hybrid each declined on all three. Selective MiniLM declined on two. For Q097, its evidence led to a raw draft claiming a 1.5% PostgreSQL slowdown. The supplied passages contained no such measurement. The current deterministic output check flagged a missing source on that draft. This check alone cannot establish what the full live pipeline would have returned.

## Latency and usage

| Method | Mean retrieval ms | Median ms | p95 ms |
|---|---:|---:|---:|
| Dense + FlashRank | 543.7 | 455.3 | 1075.9 |
| Hybrid RRF | 416.7 | 228.5 | 1276.4 |
| Hybrid + selective MiniLM | 1913.4 | 2082.1 | 4040.3 |

All 30 queries count toward timings. The selective route triggered on 16/30. It includes branch-leader checks. Measurements are one warm local run with shared fusion results. Variability across runs means that absolute timings should be interpreted cautiously.

| Method | Mean input tokens | Mean output tokens | Mean generation ms | Mean retrieval + generation ms |
|---|---:|---:|---:|---:|
| Dense + FlashRank | 2456.1 | 246.0 | 1458.1 | 1943.0 |
| Hybrid RRF | 2489.7 | 215.7 | 2055.8 | 2443.9 |
| Hybrid + selective MiniLM | 2480.3 | 205.3 | 1659.4 | 4103.6 |

These are nine cases per method, with shared calls counted in each applicable method. The last column adds component timings. It is not a live HTTP or Streamlit response benchmark. Rate-limit cooldowns are excluded. Newly recorded successful calls used 43,160 generation tokens across 16 answers and 152,199 judge tokens across 61 judge calls.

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
