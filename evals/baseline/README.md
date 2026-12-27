# Retrieval baseline · pilot 01

Open [the interactive report](results/report.html) locally. Filter questions by coverage change or document, then expand a question to see the reference and all 15 candidates. Highlighting shows exact span overlap, including small fragments below the relevance cutoff. The report includes corpus excerpts, so keep it with the evaluation data.

## Findings

The first relevant result moved up, but full evidence sometimes fell out of the final five. At rank one the hit rate rose from 7/18 to 13/18. At five, both stages hit 16/18, with different misses. The top 15 contained all annotated text for 17/18. The final five contained it for 13/18. These are retrieval measurements on a small pilot. They cannot establish answer correctness.

| Metric at five | Vector search | After FlashRank |
|---|---:|---:|
| Chunk recall | 83.33% | 80.56% |
| Precision | 24.44% | 23.33% |
| Hit rate | 88.89% | 88.89% |
| MRR | 0.590 | 0.806 |
| nDCG | 0.635 | 0.766 |
| Mean evidence coverage | 83.33% | 83.47% |
| All annotated evidence | 14/18 | 13/18 |
| Mean context tokens | 1,317 | 1,286 |

### Questions worth inspecting

- **Q005, kubelet manifest sources.** The passage introducing the sources rose from rank 14 to 1. The actual list falls across the chunk boundary and is missing even at 15. Coverage is 57.8%.
- **Q012, completions and parallelism.** The reference passage at vector rank five falls out. A returned monitoring excerpt mentions both concepts but does not define the parallelism cap.
- **Q043, work queue.** The worker configuration and exit behavior survive, but the supporting definition from the Jobs guide drops out. This may still be answerable.
- **Q046, HPA and VPA.** Reranking favors the opening and conclusion of the right file. Neither of the two annotated passages survives. The opening supplies partial context, so zero measured span overlap does not imply that no useful text was returned.
- **Q055 and Q058, Intel paging.** The CPUID passage rises from sixth to first. Both required spans for Q058 reach the final five, up from one.
- **Q080, categorical features.** The final context contains 78% of the marked text including the encoding rule. The numerical example is incomplete.
- **Q091 and Q095** ask for unsupported measurements. Both receive five results as expected for a fixed-size search. Their top cosine scores are 0.730 and 0.690. There is no answer-generation or abstention result.

For the next chunk-size comparison, hold the pipeline and pilot constant. Report full evidence and coverage under a fixed token budget alongside chunk metrics. Review Q005 and Q046 separately because the former loses evidence during initial retrieval and the latter during reranking.

## Method

The only input questions are [pilot.jsonl](../golden/pilot.jsonl). No held-out questions were run. All 11 documents are equally eligible. We used 330 chunks from the local recursive 1,000-character splitter with 120 requested overlap. Ten inputs exceed the embedding model's 512-token limit. BGE-small-en-v1.5 produced 384-dimensional vectors in local Qdrant collection `eval_baseline`. A single unmodified question retrieves 15 cosine neighbors. FlashRank ms-marco-TinyBERT-L-2-v2 scores filename plus text and returns five. No Groq, rewriting, memory, Redis, or guardrails participate.

Each question has fixed evidence spans. An evaluation chunk is a binary positive if it contains at least 20% of the non-whitespace characters of any one annotated span in the same source. This is an evaluation choice to exclude incidental overlaps. Positives are computed over the full corpus, independent of the retrieved list. A positive need not suffice to answer the question. Overlap can produce several positives for a single fact. Unannotated alternatives are not credited.

- Recall divides retrieved positives by all positive chunks. Precision divides by K. Hit counts at least one positive. MRR uses the reciprocal of the first positive rank or zero for a miss at K. Binary nDCG uses log-base-two discount and the ideal ordering of all corpus positives up to K.
- Evidence coverage takes the union of retrieved positions separately for each span and averages the covered fractions across spans. Full evidence requires 100% of every span. These two measures use all overlaps without the 20% cutoff. Each answerable question has equal weight.
- Quality includes 18 answerable cases. Performance includes all 20 questions, one sequential pass after one warmup. P95 is a linearly interpolated sample percentile. Times include local API transport and exclude model loading, ingestion, scoring and token counting. Context tokens use the untruncated BGE tokenizer on formatted chunks, not a Groq bill.
- Mean query embedding took 93 ms, Qdrant 36 ms and reranking 262 ms. Mean total was 392 ms, P50 371 ms and P95 681 ms. Corpus embedding took 147.5 seconds and collection creation plus upsert and count took 2.4 seconds. Timing is machine- and load-dependent.

## Reproduction

From the project root, with the local virtual environment, local model files and frozen snapshots in place, run these commands in PowerShell.

```powershell
.\.venv-local\Scripts\python.exe -m unittest evals.baseline.test_score
.\.venv-local\Scripts\python.exe -m evals.baseline.report
.\.venv-local\Scripts\python.exe -m evals.baseline.verify
```

The report regenerates offline from [run.json](results/run.json). Verification requires the isolated Qdrant collection. It replays each query through the application's actual search and reranking functions and checks every position. The saved run matched all 300 vector and 100 final positions. To capture another run, archive the existing results directory first, then run `python -m evals.baseline.run` with the same interpreter before generating the report. The runner creates a fresh suffixed collection when the default name already exists.

[Aggregate metrics](results/metrics.csv) · [Performance](results/performance.csv) · [Questions](results/questions.csv) · [All candidate positions](results/candidates.csv) · [Per-question scores](results/per_question_metrics.csv)
