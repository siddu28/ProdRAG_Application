# Phase 6 · Retrieval settings

[Interactive report](results/report.html) · [Context comparison](results/comparison.csv) · [Ranking quality](results/ranking.csv) · [Per-question scores](results/questions.csv) · [Control checks](results/controls.csv)

## Decision

Carry the 448/0 configuration at 30 candidates, FlashRank, final K of 10 and 2,400 tokens into answer evaluation. Compare it with the Phase 5 reference and the 256/32 alternative at 1,200 tokens. These are development results. Keep production unchanged until checking answer correctness, faithfulness, abstention and end-to-end cost.

| Size / overlap | Candidates | Final K | Token cap | Coverage | Complete | Mean tokens | Median / p95 ms |
|---|---:|---:|---:|---:|---:|---:|---:|
| 448/0 reference | 15 | 5 | None | 94.17% | 58/63 | 2,011 | 350 / 655 |
| 256/32 | 30 | 5 | 1,200 | 93.28% | 56/63 | 1,167 | 354 / 608 |
| 256/32 | 30 | 10 | 1,800 | 94.66% | 57/63 | 1,799 | 354 / 608 |
| 448/0 | 30 | 10 | 2,400 | 96.53% | 59/63 | 2,400 | 544 / 1,212 |
| 448/0 | 30 | 10 | None | 98.14% | 61/63 | 4,075 | 544 / 1,212 |

All rows above use FlashRank. The reference was measured again in this run. At 448/0, depth 30, final K 10 and 2,400 tokens, original Qdrant order reached 89.15% coverage, 54 complete cases and 112 ms median. The reranker gained 7.37 percentage points at that setting. Increasing candidate depth alone from 15 to 30 with five reranked chunks left coverage at 94.17%.

The capped leader gained 2.35 points over the reference (paired 95% interval 0 to +6.29). Question 31 on Jobs completion went from zero to full coverage. Question 58 on paging went from 50% to 98.21%. The other 61 tied. Questions 4 and 45 still had no annotated evidence in the capped context, and question 29 had partial evidence. Among the 45 answerable cases outside the pilot, coverage moved from 92.95% to 95.18%. These cases were used in earlier phases. Treat the gain as exploratory given the many comparisons and shared documents.

## Protocol

- Validate the frozen corpus hashes, payloads, model versions and development questions. Use only the three existing local evaluation collections. Each of the 70 questions gets a fresh embedding and Qdrant search at each depth (10, 15, 20, 30) and size (128/16, 256/32, 448/0). Rotate order per question. One warmup per combination is excluded.
- Score both Qdrant order and FlashRank order for final K of 3, 5, 7 or 10. Pack the first K in order, stopping at 1,200, 1,800 or 2,400 embedding tokens including source headers and any partial last chunk. An uncapped row (budget 0) accompanies each setting. The 840 live searches support 288 capped and 96 uncapped comparisons. Equivalent vector prefixes can tie across depths.
- Ranking metrics are measured before packing using the [Phase 4 relevance rule](../development/README.md). Post-packing coverage counts unique annotated non-whitespace source positions per span and averages across spans and questions. Complete counts questions with all annotated positions present. Quality uses 63 answerable cases. Cost uses all 70. The seven unsupported questions are excluded from quality. The final 30 remain reserved.
- Latency sums measured embedding and search time plus FlashRank time for reranked settings. The vector-only estimate excludes the measured reranking stage on the same request. Times exclude packing, generation and other app stages. Local latency varies across runs. Token counts use the BGE tokenizer and do not measure Groq billing. Intervals resample paired questions 10,000 times with seed 2026, without multiple-comparison correction.
- The 210 depth-15 comparisons reproduced both previous rankings. The replay script checks three questions per size and depth through the application services. The report uses the same CSVs and runs offline.

## Reproduction

Run from the project root with Phase 5 artifacts available. The runner resumes the latest checkpoint and requires local Qdrant. Archive the results directory before repeating live measurements. Scoring and reporting can use saved data offline. The final replay requires Qdrant.

~~~powershell
.\.venv-local\Scripts\python.exe -m evals.retrieval.run
.\.venv-local\Scripts\python.exe -m evals.retrieval.score
.\.venv-local\Scripts\python.exe -m evals.retrieval.report
.\.venv-local\Scripts\python.exe -m unittest evals.baseline.test_score evals.chunking.test_score evals.development.test_score evals.overlap.test_score evals.retrieval.test_score
.\.venv-local\Scripts\python.exe -m evals.retrieval.verify
~~~
