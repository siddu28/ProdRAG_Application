# Enterprise RAG evaluation corpus v1

Open [review.xlsx](review.xlsx) and filter the Development sheet to **Pilot = Yes** for the first 20 cases. Use the IDs to look up supporting excerpts in Development evidence. Keep the Test sheets closed during tuning.

## Corpus audit

This version includes every file in `DATA/true_data` and five of the 45 PDFs in `DATA/noisy_data`. Both directories supply equally valid evidence. The PDFs retain the two already used in local testing and add database analysis, machine learning and typesetting. Only one revision of the Intel document is included to avoid overlapping versions. The full [manifest](manifest.json) gives paths, SHA-256 hashes of source bytes and extracted text, tokenizer hash, page or slide boundaries and counts.

| Source | BGE tokens | Current chunks | Above 512 | Answerable questions |
|---|---:|---:|---:|---:|
| Kubernetes architecture | 3,503 | 19 | 0 | 9 |
| Jobs and CronJobs | 10,967 | 44 | 0 | 9 |
| Databricks job management | 2,344 | 10 | 0 | 9 |
| Monitoring Jobs | 3,705 | 18 | 0 | 9 |
| Redis work queue | 2,294 | 6 | 1 | 9 |
| Pod autoscaling | 4,414 | 21 | 0 | 9 |
| Intel five-level paging, revision 1.1 | 18,832 | 87 | 7 | 8 |
| Linux NUMA API | 10,707 | 55 | 2 | 8 |
| Database queries, mining and OLAP | 3,957 | 28 | 0 | 8 |
| Support vector classification | 6,459 | 32 | 0 | 8 |
| LaTeX quick guide | 2,636 | 10 | 0 | 4 |
| **Total** | **69,818** | **330** | **10** | **90** |

The active local loaders yielded 252,947 Unicode characters, 11 distinct text hashes and zero replacement characters. All 88 PDF pages yielded text. Slides 55 and 60 of the 66-slide presentation returned no text. No question depends on graphics alone. The PDF loader reported font encoding and invalid object pointer warnings. Some equations, ligatures and multi-column layouts may be imperfect. DOCX tables follow the body paragraphs in the app's extraction order. Treat the files as a fixed reading set, including historical software versions.

Token totals exclude special tokens. Chunk sizes include them. The audit reproduced the existing 1,000-character recursive splitter with 120 characters of requested overlap offline. Ten of the 330 chunks exceed the 512-token embedding limit, with a maximum of 801. These are simulated chunk counts for the 11 files, independent of what is currently indexed. No retrieval or generation scores have been calculated.

## Golden questions

[Development](development.jsonl) contains 63 answerable and seven unanswerable cases. [Test](test.jsonl) contains 27 and three. The [pilot](pilot.jsonl) is a subset of development covering all 11 sources and all eight categories. It is not an additional split. Both main splits cover every source and have no overlapping labeled evidence spans. Topics and source documents can recur in both. The holdout measures unseen questions on known documents. Avoid tuning on the combined file.

The [combined dataset](golden_dataset.json) retains the project's `rag_samples`, `question`, `reference`, `relevant_contexts`, and placeholder output fields. This is separate from the original 15-example file. The current evaluation runner needs adaptation for local authentication and split selection before live experiments. In particular, do not use reference evidence in place of missing retrieved contexts.

- 20 factual, 15 explanation, 15 troubleshooting, ten comparison, ten multi-hop, ten paraphrase, ten boundary and ten unanswerable cases. Difficulty is an initial heuristic by category.
- Every answerable case has one or more source spans. The 112 spans correspond in order to the exact strings in `relevant_contexts`. Character offsets refer to the decoded UTF-8 snapshots, starting at zero and excluding the end. Preserve original line endings. Line numbers are one-based and inclusive. PDF pages and slides are one-based file positions.
- Boundary labels mean no single baseline chunk contains all annotated text. This is a stress-test proxy. A shorter passage may still suffice. Multi-hop cases require combining separately annotated facts. Alternative supporting passages may exist, so review apparent false positives before using the labels as exhaustive relevance judgments.
- Ten unsupported questions ask for missing measurements, versions or other details. Their references explain the missing evidence. Score them separately for abstention. Exclude them from evidence recall. The domain identifies the related source, not an answer location.
- Reference answers were drafted against extracted passages and checked for source alignment. No independent human sign-off has been performed. Review the pilot first, particularly completeness, alternative evidence and the unanswerable labels. No personal chat history was used.

## Reproduce from the project root

Run in the existing local Python environment with the original DATA directory and BGE tokenizer available.

```powershell
.\.venv-local\Scripts\python.exe evals/golden/audit.py
.\.venv-local\Scripts\python.exe evals/golden/build.py --check
.\.venv-local\Scripts\python.exe evals/golden/review.py
```

The audit creates local snapshots under `storage/golden_v1` and rejects changed corpus hashes. The build validates source locations, split integrity, answerability, category counts, boundary labels and generated files. Run without `--check` to regenerate after intentional edits. [questions.psv](questions.psv) is the editable source. Each row has a source code, line ranges, category code, question and reference. Codes and split assignments are in [build.py](build.py). Keep row order stable because IDs correspond to row numbers. Use a new version for corpus changes.

Versions used were pypdf 7.4.2, python-docx 1.2.0, python-pptx 1.0.2, beautifulsoup4 4.15.0, tokenizers 0.23.3, langchain-text-splitters 1.2.0 and XlsxWriter 3.3.7 for the optional workbook.
