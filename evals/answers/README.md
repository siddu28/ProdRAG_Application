# Phase 7 · Reduced development evaluation

[Current dashboard](results/reduced/report.html) · [20 selected questions](results/reduced/sample.csv) · [Answers](results/reduced/answers.csv) · [Per-metric comparisons](results/reduced/metrics.csv)

Generation, judging and reporting now default to 448/16 and 256/32 on the fixed IDs in [reduced.py](reduced.py). The target is 40 answers, 36 answerable responses for RAGAS and four abstention checks. Keep the original 210 prepared prompts, full retrieval evidence and shared answer and judge checkpoints for reuse. Only selected prompt hashes enter the reduced judge and report. The 30 held-out questions and 12 boundary diagnostics are excluded.

The sample comprises four factual, three explanation, three troubleshooting, two comparison, two multi-hop, two paraphrase, two boundary and two unsupported questions. All 11 source documents are represented. Selection was deliberate to reuse previous work and cover every category. Earlier Kubernetes material is overrepresented, so treat this as a development comparison. It is not an independent estimate of production performance.

## Completed reduced evaluation ? December 28

**Advance 256/32 to held-out validation.** The [frozen evaluation settings](results/reduced/selected.json) retain 30 candidates, FlashRank top 10 and a 2,400-token budget. This selection applies only to the next evaluation. No held-out queries were run.

All 40 answers are saved. The judge produced 144 core scores for 36 answerable responses. Both settings correctly abstained on questions 98 and 100. Two unsupported questions are too few to infer a general hallucination rate.

| Measure | 448/16 | 256/32 |
|---|---:|---:|
| Faithfulness | 0.733 | 0.840 |
| Answer correctness | 0.600 | 0.662 |
| Answer relevancy | 0.891 | 0.908 |
| Judge context recall | 1.000 | 1.000 |
| ID precision | 18.78% | 12.84% |
| ID recall and annotated coverage | 94.44% | 94.44% |
| Total input tokens | 49,139 | 49,155 |
| Total output tokens | 5,315 | 4,129 |
| Median generation time | 1.386 s | 1.386 s |

The 256/32 setting led on three answer metrics, scored higher on correctness for 12 of 18 questions and used 22.3% fewer output tokens. Combined input and output tokens fell by 2.1%. The 448/16 setting had higher ID precision and a smaller index. The [paired intervals](results/reduced/paired.csv) for the three answer metrics all include zero. These estimates use 10,000 question-level resamples and do not account for clustering by source. Confirm the choice on the 30 reserved questions.

Review Q4 and Q22 in the dashboard. Both settings missed the annotated passage on Q4 even though the judge assigned full context recall. On Q22 both named all four SDK languages, but the judge penalized 256/32 for listing them together. The dashboard includes additional notes on unsupported details in Q48, Q57 and Q75. All original scores are retained.

## Reproduce the reduced run

Run from the project root with the local evaluation environment. Use the existing frozen inputs and ID metrics. If the local input cache is missing, rebuild it with `evals.answers.prepare`. The two Groq commands skip completed work. Rerun reporting after either checkpoint changes. Review unsupported answers individually in the shared reviews file. Missing scores are excluded from paired averages. The generator and judge accept an explicit `--full` override for the archived 70-question experiment only.

~~~powershell
.\.venv-local\Scripts\python.exe -m evals.answers.generate
.\.venv-local\Scripts\python.exe -m evals.answers.judge
.\.venv-local\Scripts\python.exe -m evals.answers.report
.\.venv-local\Scripts\python.exe -m unittest evals.answers.test_pilot
~~~

## Archived three-setting results

[Report](results/report.html) · [Answers and measured usage](results/answers.csv) · [RAGAS ID metrics](results/context.csv)

## December 28 checkpoint

69 of 210 responses are saved across 23 questions and three configurations. Both Groq models reported zero remaining requests at the end of this run. Resume from the saved checkpoints when capacity returns. The generator and judge skip completed work.

[Per-metric results](results/metrics.csv) use the same questions for each setting within a metric. [Matched results](results/matched.csv) require all four scores for all three settings before a question enters the answer averages. The cost columns include every question generated across all settings.

| Size / overlap | Faithfulness (5) | Correctness (4) | Relevancy (4) | Context recall (4) |
|---|---:|---:|---:|---:|
| 448/16 | 0.767 | 0.606 | 0.911 | 1.000 |
| 448/0 | 0.688 | 0.559 | 0.874 | 1.000 |
| 256/32 | 0.764 | 0.649 | 0.916 | 1.000 |

Q4 has only faithfulness scores. All three settings named the scheduler without retrieving the annotated evidence. The judge gave 0, 0.125 and 0.125 respectively. This explains the difference between the two faithfulness averages. Neither sample establishes a winner. The only unsupported question reviewed so far is Q100.

## Original pilot

All 210 development contexts were reconstructed from Phase 6.1 rankings. The frozen responder prompt uses empty history, 30 candidates, FlashRank top 10 and a 2,400 BGE token cap. No planner, guardrail, chat memory, answer cache or production collection was involved. The reserved 30 questions remain untouched.

The initial pilot used openai/gpt-oss-20b for six answers. Q29 tests Minikube readiness and pods, where retrieval coverage varied across configurations. Q100 asks for a TeX Live release absent from the guide. The original judge was unavailable and no separate JUDGE_GROQ key was configured. The pilot used the configured Groq account for both models.

| Setting | ID precision | ID recall | Q29 faithfulness | Q29 correctness | Q29 relevancy |
|---|---:|---:|---:|---:|---:|
| 448/16 | 17.58% | 96.83% | 0.833 | 0.497 | 0.890 |
| 448/0 | 17.54% | 96.03% | 0.375 | 0.482 | 0.875 |
| 256/32 | 12.66% | 94.18% | 0.818 | 0.784 | 0.912 |

RAGAS 0.4.4 ID precision and recall cover all 63 answerable questions per setting. A relevant chunk covers at least 20% of a gold span. A partially delivered passage earns credit only when its visible portion still qualifies. ID precision counts hits among delivered chunks. ID recall counts hits among all qualifying chunks in that index. Index granularity affects both. They differ from LLM-judged context precision and recall.

For Q29, the 120B Groq judge gave RAGAS context recall 1.0 to every setting. All three answers contained both requested commands. The judge flagged unsupported details such as extra log and describe instructions. Correctness also penalizes additional claims absent from a concise reference. Treat these as signals for review. RAGAS used structured Groq responses, local BGE embeddings and one distinct reverse question per answer for relevancy. Identical deterministic calls were cached. Optional per-chunk LLM precision was stopped after one verdict to conserve quota. No partial precision score was reported.

For Q100 all three answers explicitly said the release was unspecified. The reviewed labels apply to that single unsupported question. Six more unsupported questions remain per configuration. Timings and tokens are from successful response calls. The retrieval plus generation estimate adds earlier retrieval timings to generation and excludes rate-limit waits, retries, judging and UI work. Full application latency remains unmeasured.
