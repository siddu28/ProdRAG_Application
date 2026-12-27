# Phase 5 · Chunk overlap

[Interactive report](results/report.html) · [Summary](results/comparison.csv) · [Ranking metrics](results/metrics.csv) · [Paired intervals](results/paired.csv) · [Question details](results/questions.csv) · [Candidate offsets](results/candidates.csv)

## Findings

Use 448/0 as the lead candidate for five chunks, 256/32 for a lower-cost comparison and 128/16 when packing up to 1,200 tokens. These choices are provisional. The same development questions have been used to select sizes and overlaps. The 30 reserved questions remain untouched.

| Size / target | Mean actual overlap | Chunks | Top-five coverage | Full evidence | Budget coverage | Repeated characters @5 |
|---|---:|---:|---:|---:|---:|---:|
| 128/16 | 4.76 | 685 | 88.40% | 48/63 | 91.46% | 1.28% |
| 256/0 | 0 | 329 | 81.76% | 45/63 | 81.76% | 0% |
| 256/32 | 14.66 | 348 | 90.30% | 54/63 | 90.12% | 1.69% |
| 256/64 | 37.79 | 384 | 85.74% | 50/63 | 87.82% | 6.25% |
| 256/96 | 65.39 | 435 | 88.21% | 52/63 | 88.21% | 9.75% |
| 448/0 | 0 | 198 | 94.17% | 58/63 | 88.25% | 0% |
| 448/56 | 25.32 | 206 | 91.19% | 55/63 | 86.76% | 2.72% |
| 448/112 | 63.45 | 222 | 88.81% | 53/63 | 84.37% | 7.89% |
| 448/168 | 104.29 | 242 | 88.42% | 53/63 | 84.50% | 11.19% |

- At 256 tokens, removing the 32-token overlap reduced mean coverage by 8.54 percentage points (paired 95% interval −15.09 to −2.85).
- At 448 tokens, removing the 56-token overlap improved mean coverage by 2.99 points (−3.98 to +10.40). Six questions improved, three regressed and 54 tied. The direction remains uncertain. Over the 45 answerable questions beyond the pilot, both settings recovered complete evidence for 41.
- Compared with 256/32, 448/0 gained 3.87 points (+0.47 to +8.34) while increasing the mean top-five context from 1,222 to 2,011 tokens. At 1,200 tokens the difference reversed to −1.87 points (−7.17 to +3.51). The 128/16 benchmark had the highest budget coverage but 256/32 recovered complete evidence more often under that budget (54 versus 52).
- For 448/0, questions 4 and 31 lacked annotated evidence in the first 15 vector candidates. Questions 29, 45 and 58 had full candidate coverage and lost evidence in the final five. Next, test candidate depth separately from final context size and inspect these examples for regressions. Keep the same development set and freeze parameters before the final evaluation.

## Method

Reuse the [Phase 4 protocol](../development/README.md) on the same 11 documents. Settings are maximum content tokens / requested overlap in BGE tokens. Recursive splitting respects text boundaries. Actual overlap counts tokens in the shared source interval of each consecutive pair in the same document. Repetition measures the fraction of source character positions duplicated among the five returned passages, including whitespace, excluding headers and keeping documents separate.

Six new settings ran in isolated local Qdrant collections. Rotate the order per question after warmup. Reuse the 128/16, 256/32 and 448/56 controls from Phase 4 after verifying hashes, model versions, offsets, payloads and counts. The origin column identifies earlier timings. Latencies are descriptive across runs. All 70 questions count for cost, 63 for evidence quality. The seven unsupported questions have no evidence labels. The 50 outside the pilot were already seen in Phase 4.

Coverage averages the fraction of unique annotated non-whitespace source positions retrieved per span, then per question. The budget simulation reads the reranked 15 in order, including source headers and a possible partial final chunk. Paired intervals resample questions 10,000 times without multiple-comparison correction or clustering by document. No Groq generation, answer correctness or faithfulness measurement is included.

## Reproduction

Run from the project root. The first command requires local Qdrant, the prior collections, frozen models, documents and Phase 4 rankings. It resumes saved results. Archive the results directory to repeat live retrieval. Score and report can run offline with the saved inputs. The last command checks five queries per setting via application services, sampling coverage changes and an unsupported case.

~~~powershell
.\.venv-local\Scripts\python.exe -m evals.overlap.run
.\.venv-local\Scripts\python.exe -m evals.overlap.score
.\.venv-local\Scripts\python.exe -m evals.overlap.report
.\.venv-local\Scripts\python.exe -m unittest evals.baseline.test_score evals.chunking.test_score evals.development.test_score evals.overlap.test_score
.\.venv-local\Scripts\python.exe -m evals.overlap.verify
~~~
