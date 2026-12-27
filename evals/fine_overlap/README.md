# Phase 6.1 · Small overlaps

[Interactive report](results/report.html) · [Comparison](results/comparison.csv) · [Paired differences](results/paired.csv) · [Individual questions](results/questions.csv) · [Boundary questions and source excerpts](results/probes.json)

## Decision

Advance 448/16 to answer evaluation alongside 448/0 and 256/32. The 16-token target was the smallest tested positive overlap. It retained complete evidence for every diagnostic case with only two additional index entries compared with zero overlap. The development difference is too small to establish a general advantage. Keep production settings unchanged pending answer evaluation.

| Size / target | Actual mean overlap | Index chunks | Development coverage | Complete | Boundary complete | Repeated text |
|---|---:|---:|---:|---:|---:|---:|
| 256/32 | 14.66 | 348 | 95.06% | 58/63 | 11/12 | 2.95% |
| 448/0 | 0 | 198 | 96.53% | 59/63 | 10/12 | 0% |
| 448/16 | 3.38 | 200 | 96.60% | 60/63 | 12/12 | 0.50% |
| 448/32 | 11.45 | 202 | 95.47% | 59/63 | 12/12 | 1.31% |
| 448/48 | 20.65 | 205 | 94.89% | 58/63 | 12/12 | 2.24% |
| 448/56 | 25.32 | 206 | 93.30% | 57/63 | 12/12 | 3.01% |

Compared with zero overlap, 448/16 improved question 29 from 82.91% to 100% and reduced question 58 from 98.21% to 85.49%. The other 61 tied. The mean difference was +0.07 percentage points with a paired 95% interval of −0.61 to +0.81 points. The ranking changes by subset. Among the 45 answerable cases beyond the pilot, 448/48 led with 96.67%. These cases have appeared in earlier experiments.

256/32 retrieved full evidence for question 45 about continuously arriving work, which 448/16 missed entirely. Conversely 256/32 missed question 31 about Jobs completion. At this cap, 256/32 used 2,354 mean tokens compared with 2,400 for 448/16. Its potential savings are larger under tighter caps, as explored in [Phase 6](../retrieval/README.md).

## Boundary diagnostics

Twelve hand-authored questions each require two annotated excerpts. Six target actual breaks of 448/0 and six target breaks of 256/32. The scorer verifies the anchor chunk ends at the recorded offset and no chunk in that reference index contains both passages. This targeted design can favor alternative settings. Keep these cases separate from the golden scores and the reserved 30 questions.

The two incomplete 448/0 cases were B03 on resource requests and limits and B05 on the long-running Job manifest. In both, all evidence was present in the top 10 and half survived packing. At 448/16, one chunk could hold both spans in each case and coverage was complete. Across the 12 cases, 448/16 had nine with a single chunk containing both excerpts. The remaining three required combining chunks. At 256/32 only B02 was incomplete.

## Method and reproduction

Use 30 Qdrant candidates, FlashRank top 10 and a 2,400-token BGE budget with the Phase 6 packing and evidence rules. Score the 63 answerable development questions for quality. Include the seven unsupported questions in cost estimates. Repetition counts duplicated source character positions within the delivered context. Actual overlap averages adjacent pairs per corpus, excluding cross-document pairs. Paired intervals resample questions 10,000 times without multiple-comparison correction.

Reuse the exact 140 Phase 6 control rankings and timings for the development set. Index new overlap settings in isolated local collections and reuse embeddings for identical passage text. Run 280 fresh development searches and 72 live diagnostics with rotating configuration order. Timing comparisons across phases are descriptive. No Groq calls or answer generation. The replay checks three questions per setting via the application services.

From the repository root with the local models, frozen data, previous evaluation results and local Qdrant available, run the following. The runners reuse saved checkpoints. Scoring and report generation can use the archived runs offline.

~~~powershell
.\.venv-local\Scripts\python.exe -m evals.fine_overlap.run
.\.venv-local\Scripts\python.exe -m evals.fine_overlap.run --boundary
.\.venv-local\Scripts\python.exe -m evals.fine_overlap.score
.\.venv-local\Scripts\python.exe -m evals.fine_overlap.report
.\.venv-local\Scripts\python.exe -m unittest evals.fine_overlap.test_score
.\.venv-local\Scripts\python.exe -m evals.fine_overlap.verify
~~~
