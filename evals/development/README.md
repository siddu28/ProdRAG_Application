# Phase 4 · Development retrieval validation

[Open the offline report](results/report.html) or inspect [the comparison](results/comparison.csv) and [paired intervals](results/paired.csv).

## Decision

Keep 256/32 as a balanced candidate and 448/56 as the higher-coverage candidate for overlap tests. Retain 128/16 as the cost comparison if varying the number of chunks under a token cap. Keep production unchanged until the choice is validated.

| Size / overlap | Pilot coverage @5 | New coverage @5 | All dev coverage @5 | New coverage at 1,200 tokens | New mean tokens @5 | New median / p95 ms |
|---|---:|---:|---:|---:|---:|---:|
| 1,000 / 120 characters | 83.47% | 90.25% | 88.32% | 90.70% | 1,278 | 233 / 436 |
| 128 / 16 tokens | 82.35% | 90.81% | 88.40% | 93.27% | 639 | 163 / 243 |
| 256 / 32 tokens | 93.63% | 88.97% | 90.30% | 88.97% | 1,226 | 175 / 336 |
| 384 / 48 tokens | 89.81% | 89.01% | 89.24% | 83.89% | 1,747 | 238 / 406 |
| 448 / 56 tokens | 88.60% | 92.22% | 91.19% | 88.88% | 2,039 | 264 / 464 |

The pilot lead for 256 did not repeat. On the new questions, 448 recovered complete evidence in 41/45 cases and 256 in 39/45. The coverage difference was +3.25 percentage points with a paired 95% bootstrap interval of −2.38 to +10.95 points. Only three questions differed. IDs 31 and 45 gained full evidence with 448. ID 35 dropped from 53.54% to zero. All three differences were present at vector rank 15. Inspect [question scores](results/questions.csv) and [candidate offsets](results/candidates.csv) before adjusting the reranker.

128 led on coverage with a fixed context budget. On the new set it returned complete evidence in 36/45 cases with five chunks and 39/45 under the token cap. Longer contexts and higher retrieval scores do not guarantee more faithful answers.

## Protocol

- Reuse five isolated Qdrant collections over the same 11 documents. Validate source text, offsets, counts, versions and corpus hashes. Run one warmup per collection and rotate the order across questions. The 20 pilot questions are part of the 70 development questions. Only the other 50 are new. The final 30 remain reserved.
- Score 18 pilot and 45 new answerable questions. Include the seven unsupported questions in timing and token estimates only. No model generation, cache, guardrails, history or abstention scoring.
- Retrieve 15 candidates and rerank with FlashRank. [Ranking metrics](results/metrics.csv) use the pilot relevance rule of at least 20% of an annotated span. Recall measures the fraction of relevant chunks returned. Chunk counts change with chunk size.
- Compare evidence coverage using unique non-whitespace source positions per gold span, averaged across spans and then questions. Primary context uses the first five reranked chunks. The secondary simulation packs the ranked list of up to 15 into 1,200 embedding tokens including source headers and a possible partial last chunk. This can admit more than five small chunks. Token counts are estimates, independent of Groq billing.
- [Performance](results/performance.csv) covers embedding, search and reranking on one local run. [Breakdowns](results/segments.csv) by format, document and category can have very small samples. Paired intervals resample questions 10,000 times with seed 2026. They are exploratory, without multiplicity adjustment or clustering by document.

## Reproduce from the project root

Use the local evaluation environment and frozen Phase 3 artifacts. The first command requires the existing local collections and refuses to overwrite run.json. Archive the results directory before a fresh run. Skip that command to rescore the saved rankings. The optional final replay requires Qdrant and checks results through the application retrieval functions.

~~~powershell
.\.venv-local\Scripts\python.exe -m evals.development.run
.\.venv-local\Scripts\python.exe -m evals.development.score
.\.venv-local\Scripts\python.exe -m evals.development.report
.\.venv-local\Scripts\python.exe -m unittest evals.baseline.test_score evals.chunking.test_score evals.development.test_score
.\.venv-local\Scripts\python.exe -m evals.development.verify
~~~
