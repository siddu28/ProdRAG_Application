# Local hybrid intent routing

## Active default / rules and local BGE

With `SEMANTIC_ROUTING=true` and `GROQ_INTENT_FALLBACK=false` (both defaults), the router cannot call Groq. Explicit commands and recognizable technical troubleshooting requests take a rule path. Other questions can use local BGE for memory, conversation and follow-up detection. Uncertain personal requests can ask for clarification. Remaining requests use the original direct versus follow-up rules. An embedding failure also uses the local path. Groq still handles other application work such as safety classification, query rewriting, grounding and synthesis.

Run `.\.venv-local\Scripts\python.exe -m evals.intent.evaluate --local` to reproduce [the local benchmark](local-results.json) without overwriting the earlier Groq experiment. The existing 87 questions were reused for engineering comparison. The label accuracy figures include clarification as a miss. The split names refer to the original evaluation, and these questions are now known to the developer.

| Set | Rules baseline | Local hybrid |
|---|---:|---:|
| Initial | 18/34 | 28/34 |
| Expanded | 15/27 | 24/27 |
| Original holdout | 15/26 | 24/26 |
| Combined | 48/87 | 76/87 |

There were 29 fixed-rule decisions, 29 confident BGE decisions and 29 local fallbacks. Eight of the 11 misses were clarification requests. Two document questions took the follow-up path and one thanks message took the direct path. Classification used zero LLM calls. The separate worker-node troubleshooting regression takes the direct rule path without embedding for classification. Document retrieval still embeds the query.

## Optional Groq fallback / previous configuration

To re-enable the previous configuration, set `GROQ_INTENT_FALLBACK=true` and restart the API. The historical results below cover that configuration.

The application uses [semantic_router.py](../../app/agents/semantic_router.py) after input privacy prechecks. The existing input and output guardrails still run. The router only classifies the current utterance. The existing follow-up planner resolves references from filtered conversation history.

1. Route clear social, memory, explicit save and compound requests using the original fixed rules. Set SEMANTIC_ROUTING=false and restart for the original router.
2. For remaining requests, use the existing local BGE-small-en-v1.5 model. Cache only the normalized example matrix in process memory on first use. Rebuild after restart. Take the maximum cosine per intent. The margin is the difference between the two strongest distinct intents.
3. Accept a top score of at least 0.75 with a margin of at least 0.06. A proposed past experience without retrospective wording is ambiguous even with a high score. This helps distinguish a current Redis failure from recalling an earlier fix.
4. On uncertainty, call the Groq classifier with only the current message and a fixed label schema. Reject unknown labels and extra fields. On failure or ambiguity, request clarification. No user IDs, new memory writes or tool arguments can be selected by the model. Explicit commands and automated memory extraction remain subject to their existing validation.
5. Reuse authenticated handlers. Previous-question recall skips prior recall turns via stored history_scope metadata. Topic history uses scoped PostgreSQL search with semantic ranking. Name, preference and profile queries read the saved profile. Episodic recall can use Qdrant. The three document routes retain existing retrieval, version filters and answer checks.

Logfire's Local intent router span records label, source, score and margin. Streamlit shows the source under How this answer was found. A local classification does not imply that the rest of the pipeline uses no Groq calls.

## Evaluation on 29 December 2026

The [golden set](golden.json) is hand-written in English. We compared 16 threshold combinations on 29 development messages outside the initial rules. Among combinations with zero incorrect accepted labels, 0.75/0.06 accepted the most messages (21/29) in the final score-only sweep. The extra retrospective check can still defer a decision. These scores are similarities, not probabilities.

The original [34-case run](first-pass.json) and [61-case expansion](validation.json) informed changes to the example bank and fallback prompt. Their results are development evidence. The 26-question holdout was kept separate. The final script checks for exact overlaps with routing examples. The three sets below are disjoint. Scope, extracted keywords and answer quality were not scored by the label benchmark.

| Set | Original | Hybrid first attempt | After retrying unavailable classifications |
|---|---:|---:|---:|
| Initial comparisons | 18/34 | 34/34 | 34/34 |
| Expanded comparisons | 15/27 | 27/27 | 27/27 |
| Holdout | 15/26 | 20/26 | 26/26 |
| Combined | 48/87 | 81/87 | 87/87 |

The first attempt produced six clarification replies when fallback was unavailable. Only the evaluation runner retried those six. The application asks for clarification. The [final results](results.json) mark the retried rows. Success after retries on a small synthetic set does not establish production accuracy.

| Final route source | Count | Median warm routing time |
|---|---:|---:|
| Fixed rules | 23 | 0.05 ms |
| Local BGE | 39 | 9.64 ms |
| Groq | 25 | 272.2 ms |

62/87 decisions stayed local. The 25 completed fallback calls used 9,507 reported tokens. Timings exclude failed attempts, initial example embedding, guardrails, document retrieval and generation. In a separate service smoke test, three previous-question paraphrases returned the correct earlier message from temporary PostgreSQL data with no generation calls or document search.

## Reproduce

From the repository root with the existing local model, use PowerShell. The offline command prints the threshold grid. The live command consumes Groq quota and rewrites results.json. Retry only with unchanged examples, model and code.

```powershell
.\.venv-local\Scripts\python.exe -m evals.intent.evaluate
.\.venv-local\Scripts\python.exe -m evals.intent.evaluate --live
.\.venv-local\Scripts\python.exe -m evals.intent.evaluate --live --retry-unavailable
```

