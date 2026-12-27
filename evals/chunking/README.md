# Chunk size experiment · first pilot

**Advance the 256-token splitter with 32-token target overlap to development validation.** It achieved the best evidence coverage both at five chunks and at 1,200 tokens. Keep 384 as a comparator. It tied on full evidence at five chunks, had the highest nDCG and never reduced top-five coverage relative to baseline on this pilot. It used 47% more tokens than 256.

[Explore the interactive results](results/report.html) in a browser. The budget buttons change the cards, question heatmap and paired differences. Stage and K change the retrieval table independently.

| Splitter | Recall@5 | Hit@5 | MRR@5 | nDCG@5 | Coverage@5 | Full@5 | Coverage at 1,200 | Full at 1,200 | Mean tokens@5 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Original | 80.6% | 88.9% | .806 | .766 | 83.5% | 13/18 | 83.0% | 12/18 | 1,286 |
| 128 | 77.8% | 88.9% | .707 | .663 | 82.3% | 12/18 | 87.0% | 13/18 | 636 |
| **256** | **91.7%** | **100%** | **.843** | .831 | **93.6%** | **15/18** | **93.0%** | **15/18** | **1,212** |
| 384 | 89.8% | 94.4% | .843 | .837 | 89.8% | 15/18 | 84.5% | 13/18 | 1,782 |
| 448 | 88.0% | 94.4% | .807 | .817 | 88.6% | 14/18 | 81.5% | 14/18 | 2,033 |

## What changed

The 256-token run indexed 348 chunks. No token configuration exceeded the embedding limit. The baseline had ten oversized chunks. Mean top-five context shrank 5.8% with 256. Its median retrieval latency fell from 347 to 236 ms, while its P95 increased from 631 to 684 ms. Treat tails as noisy on 20 observations.

At 256 tokens, reranking increased first-position hits from 9 to 14 out of 18 and top-five coverage from 91.5% to 93.6%. At 448 tokens, initial top-15 vector search covered all annotated evidence on all 18 questions. Only 14 retained all evidence after selecting the final five.

Compared with baseline, 256 improved coverage on five questions, tied on eleven and declined on two. The mean change was +10.2 percentage points with an exploratory paired interval of −3.3 to +26.0 points. The fixed-budget change was +10.0 points with an interval of −2.5 to +25.0. The pilot does not establish a definitive winner.

| Question | Baseline coverage | 256 coverage | Observation |
|---|---:|---:|---|
| Q005 · Kubelet input sources | 57.8% | 100% | The complete list now fits in the retrieved evidence. |
| Q012 · Job completions and parallelism | 0% | 100% | The definition survives reranking. |
| Q043 · Redis workers | 66.7% | 100% | Supporting evidence from both documents is present. |
| Q046 · HPA versus VPA | 0% | 61.1% | Partial recovery. Coverage drops to 50% under the token cap. |
| Q058 · Five-level paging | 100% | 50% | One of the two annotated passages is missing. |
| Q074 · Customer spending query | 100% | 74.3% | Part of the annotated explanation is missing. |
| Q080 · Categorical encoding | 78.0% | 100% | Both the rule and numerical example are covered. |

## Design

Run only [the 20 pilot questions](../golden/pilot.jsonl) on the 11 frozen sources. Each source is valid evidence. Of these cases, 18 have annotated evidence and two are unanswerable. The latter contribute to cost statistics only. No queries went through conversation history, Redis, guardrails, a planner or answer generation. The held-out split was not used.

- Size 0 in output files means the original recursive character baseline of 1,000 characters with 120 requested overlap. The other sizes are BGE WordPiece content tokens, excluding special tokens. LangChain recursive splitting uses the same separator priority with 12.5% requested overlap. Boundaries can reduce actual overlap. Every non-whitespace character is accounted for in source order. Duration measurements reflect this machine under local load.
- Each new configuration has a separate Qdrant collection. All use local BGE-small-en-v1.5, 384 dimensions, cosine distance, 15 candidates and the same FlashRank TinyBERT model with filenames prepended. The indexing driver passes batches of four to bound peak memory. Indexing times exclude model initialization. The existing baseline collection was queried again for comparable timings and to capture the full reranked order.
- **Top five** follows the app's current context selection. **Budget** simulates a separate packing policy. Read up to 15 results in rank order until 1,200 BGE tokens, including source labels and the CONTENT prefix. Permit only the visible prefix of the last chunk. If the remaining budget cannot fit the label plus any source text, stop. This policy can use more than five small chunks. It is an offline calculation, not a deployed change. The budget is close to the original baseline's median 1,214 tokens.
- Retain the [baseline scoring definitions](../baseline/README.md). A positive chunk overlaps at least 20% of a labeled span in the correct source, measured in non-whitespace characters. Binary recall, precision, hit rate, MRR and nDCG use this judgment. Their denominators can change with chunking. Coverage averages the fraction of each reference span recovered after unioning all visible characters, then averages over questions. Full evidence requires every reference span to be covered completely. This is strict and can miss alternate valid passages. Use coverage for cross-size comparison.
- For exploratory uncertainty, resample 18 paired question IDs with replacement 10,000 times, fixed seed 2026. The 2.5th and 97.5th percentiles of differences versus baseline are descriptive. This pilot is small, includes questions sharing documents and compares four alternatives. Use the larger development split before selecting a production policy.
- Timing is one warm pass per configuration after an excluded warmup. Query embedding, local Qdrant transport and ranking are included. P95 is interpolated and sensitive to outliers. The token count is a local context estimate, not a Groq billing measurement. These experiments do not measure faithfulness or answer correctness.

## Files and reproduction

[Dashboard](results/report.html) · [Summary](results/comparison.csv) · [All K values](results/metrics.csv) · [Paired changes](results/paired.csv) · [Timings](results/performance.csv) · [Per question](results/questions.csv) · [Candidates and offsets](results/candidates.csv)

Run from the project root using the local environment and the original [frozen snapshots](../golden/README.md). Raw files hold model versions, collection names, hashes, rankings and timings. The baseline collection must exist for a live run. No production collection is replaced.

```powershell
.\.venv-local\Scripts\python.exe -m unittest evals.baseline.test_score evals.chunking.test_score
.\.venv-local\Scripts\python.exe -m evals.chunking.run
.\.venv-local\Scripts\python.exe -m evals.chunking.report
.\.venv-local\Scripts\python.exe -m evals.chunking.verify
```

The runner skips completed raw files. To repeat the live experiment, first archive the results directory. New collections receive suffixes when the default names exist. Report generation works offline from saved rankings. Verification checks saved metrics and replays all questions against the evaluation collections through the application search and ranking functions.
