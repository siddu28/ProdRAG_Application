# Phase 8 · Held-out validation

[Report](results/report.html) · [Answers and review notes](results/answers.csv) · [Scored IDs and means](results/metrics.csv) · [Evidence retrieval](results/context.csv)

## Scope

The [Phase 7 selection](../answers/results/reduced/selected.json) was frozen before opening the 30 test cases. This evaluates a single technical query against an existing local evaluation index, followed by the app's technical responder prompt with empty history. The test does not measure authentication, routing, query rewriting, guardrails, history, cache or browser latency. No application settings or production collections were changed.

The split contains 27 answerable questions and three unsupported ones from the same 11 documents used in development. This measures generalization to unseen questions on those documents. Keep the results as a held-out record. Tuning against these cases would require a fresh test set for an independent comparison.

## Findings

- Each query used 30 Qdrant candidates, FlashRank top 10 and a 2,400 BGE token cap, including source headings and a possible partial last passage. The 348 stored payloads and offsets were checked against the frozen corpus before retrieval.
- Mean annotated evidence coverage was 95.65% at vector depth 30 and 92.59% after reranking and packing. Of 27 answerable cases, 25 retained complete evidence. Q9 had no annotated evidence in the first 30. Q44 had 82.66% coverage there and lost it at reranking. A different passage offered a similar wait command. Coverage uses the same span-level rule as development. ID precision and recall use the Phase 7 RAGAS overlap threshold.
- All 30 answers were generated. For all 27 answerable cases, an assistant review found the core information in the reference present in the answer. This is a narrow check of requested facts. Extra statements, attribution and quotations may still be unsupported. In particular, see Q9, Q33, Q53 and Q61. The three unsupported answers all declined to invent measurements.
- The judge used the Phase 7 structured Groq and local BGE adapters. All 108 scores are complete for 27 answerable questions. The three unsupported questions were reviewed separately. The evaluation leaves production unchanged.
- For Q15, the judge treated two values as belonging to a different job. Both values occur in the original database-backup manifest, whose continuation appears before its header in the retrieved context. The review note records this discrepancy without changing the score.

## Final comparison

| Mean metric | Development (18) | Held-out (27) |
|---|---:|---:|
| Faithfulness | 0.840 | 0.804 |
| Answer correctness | 0.662 | 0.676 |
| Answer relevancy | 0.908 | 0.866 |
| Judge context recall | 1.000 | 0.963 |
| Annotated coverage | 94.44% | 92.59% |

The samples contain different questions. These differences are descriptive. Keep 256/32 as the candidate for a staged application test. Review unsupported elaborations and passage ordering before a rollout. The held-out results do not establish how the other chunk sizes would perform on these questions.

## Reproduce

No further Groq calls are needed. The judge skips completed scores. Run the report and tests offline to verify the saved results.

~~~powershell
.\.venv-local\Scripts\python.exe -m evals.heldout.judge
.\.venv-local\Scripts\python.exe -m evals.heldout.report
.\.venv-local\Scripts\python.exe -m unittest evals.heldout.test_results
~~~

For a new local checkout, reconstruct ignored inputs from the saved rankings with `python -m evals.heldout.run` in the local environment. The generator `python -m evals.heldout.generate` skips saved answers and sends any missing prompts to Groq. Review labels are keyed by answer and are independent of judge scores.
