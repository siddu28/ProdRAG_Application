# Phase 4 / Hybrid search optimization

## Experiment

We kept all 348 chunks, BGE, BM25 and the 256/32 split fixed. The experiments use 70 development turns for timings and the same 63 labeled answerable questions for ranking quality. The reserved test set stays closed. No generation, guardrails, cache, ingestion or production configuration changes.

- Fetch the top 50 from each branch. Replay all 27 combinations of dense and sparse cutoffs 20, 30, 50 and reciprocal rank constants 10, 30, 60. Use one-based ranks, sum 1/(constant + rank) and break ties by chunk ID. Native Qdrant fusion is a separate control. All 70 top-30 candidate sets per branch match Phase 3. Some BM25 rank orders changed.
- Select the compact configuration by highest evidence coverage at ten, then nDCG@10, Recall@5 and smaller combined depth. The winner used 20/20 and constant 10. Its union has at least 22 candidates. Also run 50/50 with constant 10 to support full 20/30/50 reranking. Native Phase 3 30/30 fusion supplies a third pool with 20/30 reranking depths.
- Score 50 distinct pairs per question per model. Use CPU ONNX Runtime, three intra-op threads, batches of ten, 512-token truncation and filename plus text. Replay scores within each candidate prefix. This controls model input across strategies, though quantization and batch composition can change ranks compared with FlashRank's full-batch invocation. Verify the native selective MiniLM shortlist separately in its actual input order.
- Selective policy reranks only if the two branches have different first hits. This is an experiment in disagreement as a signal of uncertainty. There were 24 such turns out of 70. No additional LLM calls. The larger BGE cross-encoder was deferred because available RAM was below 1 GiB.
- The identifier subset is a heuristic for acronyms, digits, mixed case or punctuation within words. It contains 43 answerable questions. The existing paraphrase category contains seven. Groups can overlap. They do not support broad conclusions about other domains.

## Development results

| Ranking method | Recall@5 | Recall@10 | MRR@10 | nDCG@10 | Coverage@10 |
|---|---:|---:|---:|---:|---:|
| Dense + FlashRank baseline | 92.59% | 94.18% | .8571 | .8620 | 95.06% |
| BM25 | 93.92% | 98.15% | .8823 | .8921 | 98.03% |
| Native RRF | 96.83% | 97.88% | .8788 | .8901 | 98.24% |
| Compact fusion | 92.86% | 98.68% | .8494 | .8641 | 98.65% |
| Native + TinyBERT 20 | 92.86% | 96.83% | .8683 | .8709 | 97.44% |
| Native + MiniLM 20 | 92.86% | 98.15% | .9021 | .9033 | 98.65% |
| Native + selective MiniLM 20 (replay) | 96.83% | 98.68% | .8947 | .9059 | 98.65% |
| Compact + selective MiniLM 20 | 96.03% | 98.68% | .8968 | .9040 | 98.65% |
| Wide + MiniLM 50 | 90.21% | 97.88% | .9017 | .9012 | 98.85% |

The apparent gain over native RRF is small. In the selective native replay, only one question improved Recall@10. nDCG improved for five and fell for two. A paired bootstrap over 63 questions gives a descriptive 95% nDCG change interval of -0.0162 to +0.0498. The same development data selected the shortlist. This interval is exploratory.

Native and selective native replay both reached 98.84% Recall@10 on identifier questions and 92.86% on paraphrases. Dense + FlashRank reached 93.41% and 92.86% respectively.

## Confirmation and decision

Running the exact native top 20 in their actual order on the 24 selected queries changed Recall@10 to **97.88%**, identical to native RRF on every question. Recall@5 was 96.83%, MRR@10 .8947, nDCG@10 .9031 and coverage 98.24%. The apparent one-question recall gain did not survive confirmation. The selected calls added 2.83 seconds on average (p95 4.31 seconds), or 970 ms averaged across all 70 questions. This excludes branch-disagreement detection overhead. The MiniLM worker's observed peak working set was about 305 MiB during the main replay.

**Recommendation for Phase 5** ? Trial native hybrid RRF (30 per branch, 10 final) with reranking configurable. Keep BM25, compact fusion and the existing dense + FlashRank path as comparisons. Native RRF has the best early recall among the low-cost choices. Compare final answer quality on held-out data before choosing a default.

## Runtime and reproducibility

Two rotating warm passes over 70 questions gave median search times of 11.6 ms for BM25, 37.8 ms for native RRF and 36.4 ms for compact fusion. Native top-ten sets matched Phase 3 in 129/140 repeats. Recall was stable, but mean nDCG changed from .8901 to .8872. Avoid treating tiny differences as decisive. Timings are retrieval-only, not user-facing response latency.


Use the local virtual environment from the project root. Place [MiniLM-L6](https://huggingface.co/cross-encoder/ms-marco-MiniLM-L6-v2/tree/233902d25c440f23af6f7d6e94d2946bac0bee0a) tokenizer.json and onnx/model_quint8_avx2.onnx (renamed model.onnx) in storage/models/minilm-l6. The encoder outputs contain model and tokenizer hashes. Run the modules in order after Phase 3.

```powershell
$env:LOCAL_RAG='true'
$env:RAYON_NUM_THREADS='2'
python -m evals.hybrid.optimize
python -m evals.hybrid.prepare
python -m evals.hybrid.encoder mini
python -m evals.hybrid.encoder tiny
python -m evals.hybrid.score_optimization
python -m evals.hybrid.verify_optimization
python -m evals.hybrid.repeat
python -m evals.hybrid.encoder mini --confirm
python -m evals.hybrid.confirm
```

[Grid](results/sweep.json) / [Replay metrics](results/optimization.json) / [Per-question results](results/optimization.csv) / [Paired changes](results/paired.json) / [Repeated searches](results/repeat.json) / [Confirmation](results/confirmed.json)
