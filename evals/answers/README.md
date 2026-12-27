# Phase 7 · Answer evaluation pilot

[Report](results/report.html) · [Answers and measured usage](results/answers.csv) · [RAGAS ID metrics](results/context.csv)

## Scope and conclusions

All 210 development contexts were reconstructed from Phase 6.1 rankings. The frozen responder prompt uses empty history, 30 candidates, FlashRank top 10 and a 2,400 BGE token cap. No planner, guardrail, chat memory, answer cache or production collection was involved. The reserved 30 questions remain untouched.

The Groq responder returned six answers from openai/gpt-oss-20b. The two questions were deliberately selected to check both answer types. Q29 tests Minikube readiness and pods, where retrieval coverage varied across configurations. Q100 asks for a TeX Live release absent from the guide. This is a workflow check and cannot establish a winner. The last observed Groq headers showed 12 responder requests and 3 judge requests remaining. The original judge was unavailable and no separate JUDGE_GROQ key was configured. The pilot used the configured Groq account for both models. 204 answers are still outstanding.

| Setting | ID precision | ID recall | Q29 faithfulness | Q29 correctness | Q29 relevancy |
|---|---:|---:|---:|---:|---:|
| 448/16 | 17.58% | 96.83% | 0.833 | 0.497 | 0.890 |
| 448/0 | 17.54% | 96.03% | 0.375 | 0.482 | 0.875 |
| 256/32 | 12.66% | 94.18% | 0.818 | 0.784 | 0.912 |

RAGAS 0.4.4 ID precision and recall cover all 63 answerable questions per setting. A relevant chunk covers at least 20% of a gold span. A partially delivered passage earns credit only when its visible portion still qualifies. ID precision counts hits among delivered chunks. ID recall counts hits among all qualifying chunks in that index. Index granularity affects both. They differ from LLM-judged context precision and recall.

For Q29, the 120B Groq judge gave RAGAS context recall 1.0 to every setting. All three answers contained both requested commands. The judge flagged unsupported details such as extra log and describe instructions. Correctness also penalizes additional claims absent from a concise reference. Treat these as signals for review. RAGAS used structured Groq responses, local BGE embeddings and one distinct reverse question per answer for relevancy. Identical deterministic calls were cached. Optional per-chunk LLM precision was stopped after one verdict to conserve quota. No partial precision score was reported.

For Q100 all three answers explicitly said the release was unspecified. The reviewed labels apply to that single unsupported question. Six more unsupported questions remain per configuration. Timings and tokens are from successful response calls. The retrieval plus generation estimate adds earlier retrieval timings to generation and excludes rate-limit waits, retries, judging and UI work. Full application latency remains unmeasured.

## Resume

Use the existing local environment from the project root. The first two steps work offline. The local inputs file contains source excerpts and is excluded from Git. The generation and judge commands send development data to Groq. Run them when capacity permits. The default generation scope is the pilot. The full flag includes remaining development prompts. The judge resumes from saved outputs, with an optional --judge-precision flag for expensive per-chunk scoring. Review additional unsupported answers separately before aggregating abstention.

~~~powershell
.\.venv-local\Scripts\python.exe -m evals.answers.prepare
.\.venv-local\Scripts\python.exe -m evals.answers.context
.\.venv-local\Scripts\python.exe -m evals.answers.generate --full
.\.venv-local\Scripts\python.exe -m evals.answers.judge
.\.venv-local\Scripts\python.exe -m evals.answers.report
.\.venv-local\Scripts\python.exe -m unittest evals.answers.test_pilot
~~~
