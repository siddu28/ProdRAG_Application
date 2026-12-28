# Query transformation and guardrail checks

## Current local guardrails

The framework integration supersedes the original rules-only privacy design below. Run `python -m evals.transform.framework_checks` with the local Presidio container running. It replays 85 applicable earlier scenarios and exercises 20 additional cases. The separate unit suite covers the remaining 15 empty-evidence cases. On the 70-question development scan, Q093 was blocked because its job ID matched the card detector. See the [interview guide](../../docs/Guardrails-interview-guide.md) for the detailed scope and limitations.

## Development replay

Run `python -m evals.transform.run` from the root in the local virtual environment. The runner checks the frozen eval_recursive_256 collection and reuses development questions only. It compares original and expanded standalone queries using 30 cosine candidates, FlashRank top 10 and 2,400 BGE tokens. The runner writes expansion.csv. No generation or caching is involved.

Nine of 70 development questions were routed as direct and changed by the acronym list. Q098 was unsupported and excluded from quality. All eight measured cases are paired. Precision, recall and MRR use the first ten reranked passages. Coverage and completeness use packed passages.

| Metric | Original | Expanded |
|---|---:|---:|
| Mean annotated coverage | 95.13% | 100% |
| Complete evidence | 7/8 | 8/8 |
| MRR@10 | 0.9062 | 0.9167 |
| Recall@10 | 95.83% | 100% |
| Precision@10 | 11.25% | 12.50% |

Only Q046 changed coverage, from 61.08% to 100%. The other seven were already complete. These results are specific to this development subset. The timings include cold start effects and fixed ordering. There is no new held-out RAGAS estimate. The historical Phase 8 results predate these changes.

## Guardrail calibration

On the saved Phase 6 development rankings for 256/32 at depth 30, the top FlashRank scores ranged from 0.00064 to 0.99969 on supported questions and 0.52729 to 0.99797 on unsupported questions. A threshold of 0.85 selects 14 of 63 supported and four of seven unsupported questions for extra review. At 0.90 the corresponding counts are 15 and four. We use 0.85 as a review trigger. Even a high score can accompany an unanswerable question.

Run `python -m unittest discover -s tests` with LOCAL_RAG=true. The local guardrail suite checks 25 normal questions, 15 instruction overrides, 10 suspicious passages, 10 sensitive values, 15 empty-evidence scenarios, 10 cross-account requests, five unsafe memory commands and 10 invalid outputs. Additional tests simulate checker failure, unsupported claims, citation correction, planner drift and mismatched Qdrant payloads. The 100 rule scenarios are regression checks. They do not estimate real-world detection rates. The 15 empty-context cases test deterministic refusal when no evidence survives. A separate live test used a missing nginx p99 measurement with retrieved passages.

## Runtime behavior before framework integration

The local planner expands known standalone abbreviations without a model call. Follow-ups and multi-part searches use recent thread turns without the injected account profile. Rewrites that drop technical identifiers or numbers, introduce new identifiers, change negation presence, fail lexical checks or contain flagged instructions fall back to the original. These heuristics cannot guarantee meaning preservation.

Local input checks run before account memory and remote classifiers. Recognized private data and instruction overrides are rejected without saving the turn. A separate existing Groq input classifier handles non-memory routes. Upload names are checked. Upload contents remain stored locally and indexed as before. Suspicious retrieved passages are removed before reranking and inclusion in model prompts. Raw source files, old transcripts and existing memory records are not retroactively scrubbed.

Generated answers must cite a retrieved filename or abstain. Low ranking confidence, a missing rank score, measurement questions, new numbers and limited topical overlap can trigger a Groq evidence check. A correctable failure permits one regeneration. Insufficient evidence produces an abstention and no cache write or automatic episode. Failed checks do not release draft text. Cached answers have a new scope and repeat local source and output checks. Filename validation cannot establish claim-level grounding. The same Groq model pool handles selective review and generation.

The local rules use patterns and Unicode normalization. They do not provide exhaustive PII detection or prompt injection prevention. They can discard useful excerpts. No Presidio or NeMo dependency was added. Logfire spans expose strategy, counts and decisions. Existing ingestion traces can include filenames.
