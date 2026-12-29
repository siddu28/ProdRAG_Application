# Hybrid search / Phase 1 baseline

**Decision.** Keep dense + FlashRank as the comparison for the final top 10. Compare candidate retrieval separately against dense top 30. No BM25 scores have been measured yet.

## Results on the development split

| Method | K | Recall | Precision | MRR | nDCG | Queries with a hit | Evidence coverage |
|---|---:|---:|---:|---:|---:|---:|---:|
| Dense | 5 | 83.60% | 21.59% | 0.7132 | 0.7143 | 57/63 | 87.19% |
| Dense + FlashRank | 5 | 92.59% | 24.44% | 0.8571 | 0.8555 | 61/63 | 94.27% |
| Dense | 10 | 87.83% | 11.59% | 0.7172 | 0.7302 | 59/63 | 91.04% |
| Dense + FlashRank | 10 | 94.18% | 12.54% | 0.8571 | 0.8620 | 61/63 | 95.06% |
| Dense candidate pool | 30 | 96.03% | 4.34% | 0.7187 | 0.7537 | 61/63 | 96.09% |

At 10, reranking improved recall for seven questions, reduced it for Q046 (HPA vs VPA) and tied on 55. It recovered hits for Q045 (continuous workers) and Q057 (large pages). Q004 (hardware and anti-affinity scheduling) and Q031 (Jobs and COMPLETIONS 0/1) had no relevant chunk anywhere in the 30 candidates. Check whether BM25 adds their labeled evidence and whether fusion retains it. Inspect the full development set for regressions.

| Warm elapsed time, ms | Mean | Median | p95 |
|---|---:|---:|---:|
| Dense embedding + Qdrant | 148.1 | 108.3 | 371.1 |
| FlashRank step alone | 220.8 | 207.1 | 325.2 |
| Dense through reranking | 369.0 | 312.3 | 654.9 |

## Protocol for future comparisons

- Run from the repository root with `.\.venv-local\Scripts\python.exe -m evals.hybrid.baseline`. A repeat overwrites the three result files. Requires the existing frozen collection, model files, golden corpus and prior retrieval experiment artifacts.
- Read-only Qdrant collection `eval_recursive_256`, 11 documents, 348 chunks, recursive BGE token splitting at 256/32. BAAI/bge-small-en-v1.5 with cosine search, followed by FlashRank ms-marco-TinyBERT-L-2-v2 on filename and text. One warm-up, then one pass over 70 original development queries. Both methods use identical candidates. All 70 top-ten orders for both stages matched the earlier 256/32 depth-30 run.
- This isolates retrieval before token packing. No query rewrite, chat context, cache, passage screening, Groq or answer generation. Timings are machine-dependent. Repeat the dense control alongside hybrid to compare latency fairly.
- Quality is macro-averaged over 63 answerable questions. All seven unanswerable cases contribute timing and raw rankings only. Keep the 30 test cases out of hybrid tuning.
- A relevant chunk covers at least 20% of the non-whitespace characters of any labeled evidence span in its source. Recall divides retrieved relevant chunks by all relevant chunks. Precision divides by K, so even perfect recall can have low precision when there are few relevant chunks. MRR uses the first relevant rank through K. nDCG uses binary gains. Evidence coverage measures the union of retrieved characters per gold span, averaged within each question.
- [Summary and environment](results/summary.json) / [Per-question metrics](results/questions.csv) / [Ranked IDs, scores and timings](results/rankings.json)

## Phase 2 / Isolated hybrid index

Run `.\.venv-local\Scripts\python.exe -m evals.hybrid.index` from the repository root after Phase 1. Place [Qdrant's English stopword file](https://huggingface.co/Qdrant/bm25/resolve/main/english.txt) at `storage/models/bm25/english.txt` without changing the line endings. The script checks its SHA-256 before use. It creates `eval_hybrid_256_32_bm25_v1` only when absent. For an existing collection it runs verification only, including a fresh comparison with the baseline, and refreshes the local [index report](results/index.json).

- The 348 IDs, source offsets, text and payloads come from the frozen 11-document evaluation set. The named `dense` vector copies the baseline's 384-dimensional BGE cosine vector. No private uploads or account memories are included.
- The named `bm25` sparse vector uses FastEmbed Qdrant/bm25 on chunk text only, English stemming and stopword removal, k=1.2 and b=0.75. The measured mean effective length is 84.27 BM25 terms per chunk, distinct from the BGE token limit. Qdrant applies collection IDF. Use `bm25().query_embed` for queries, not the document encoder.
- Full readback verifies IDs, metadata, vector values and schema. Three smoke queries check dense top-10 parity, sparse results and native RRF fusion. These probes establish functionality only. Phase 3 will compare retrieval quality using the development split. The application and its ingestion configuration are unchanged.

## Phase 3 / Paired retrieval comparison

Run `python -m evals.hybrid.compare` and then `python -m evals.hybrid.verify_comparison` in the local environment. The first command replaces the three comparison artifacts. The second independently checks the metrics from the saved ranks. [Results](results/comparison.json) / [Query details](results/comparison.csv) / [Rankings and timings](results/comparison_rankings.json)

The same 70 development queries and 348 frozen points were used throughout. Ranking scores are macro averages across 63 answerable questions, before token packing. The seven unanswerable cases contribute timing only. Sparse results with fewer than K hits pay a penalty for every missing slot. Qdrant 1.15.5 used native default RRF with up to 30 candidates per branch and 30 after fusion. FlashRank received the same filename and chunk text format for both reranked variants. Both dense top-10 orders reproduced Phase 1 on all 70 questions.

| Run | Recall@5 | P@5 | Recall@10 | P@10 | MRR@10 | nDCG@10 | Coverage@10 | p50 ms | p95 ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| A Dense | 83.60% | 21.59% | 87.83% | 11.59% | .7172 | .7302 | 91.04% | 113 | 895 |
| B BM25 | 93.92% | 24.13% | 98.15% | 13.02% | .8823 | .8921 | 98.03% | 85 | 565 |
| C Dense + BM25 + RRF | 96.83% | 25.40% | 97.88% | 13.02% | .8788 | .8901 | 98.24% | 123 | 705 |
| D C + FlashRank | 94.18% | 24.76% | 97.35% | 12.86% | .8622 | .8724 | 98.24% | 429 | 1017 |
| E Dense + FlashRank | 92.59% | 24.44% | 94.18% | 12.54% | .8571 | .8620 | 95.06% | 410 | 1406 |

### Interpretation

- Candidate Recall@30 rose from 96.03% for dense to 99.21% for both BM25 and RRF. Q004 and Q031 were absent from dense top 30. BM25 placed both first. RRF placed them second and first respectively. FlashRank after fusion placed them first and fifth.
- D versus E improved Recall@10 for those two questions and tied on the other 61. B, C and D all reached 63/63 hits at ten. A hit requires only one relevant chunk. Each of B, C and D fully covered the labeled evidence for 60/63 questions.
- For Q046, HPA vs VPA, C placed all three relevant chunks at ranks 3, 5 and 10. FlashRank pushed one to rank 13. Adding FlashRank to fusion also lost the top-five hit for Q075.
- Timing includes local query encoding and Qdrant payload retrieval. A/E and C/D share their respective search, with E and D timed through the end of reranking. Branch order rotates after warm-up. High p95 variation warrants repeated timing before deployment.
- Carry B and C forward as controls for Phase 4. C leads at five and on evidence coverage, while B leads at ten and on median latency. The small gap at ten does not establish a general winner. No held-out questions, Groq generation, guardrails, caching or app changes in this run.

## Phase 4 / Optimization

[Experiment results, confirmation and recommended configuration](phase4.md)

## Phase 6 / Final evaluation

[Held-out retrieval, RAGAS results and final recommendation](phase6.md)
