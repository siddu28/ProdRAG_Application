# Phase 2 · Local injection screening

The local API uses [Protect AI DeBERTa v3 base v2](https://huggingface.co/protectai/deberta-v3-base-prompt-injection-v2), an English prompt injection classifier. The CPU model scores token windows independently. Scores are routing signals, not calibrated probabilities. It does not detect every jailbreak, unsafe topic or instruction embedded in long text. The output rails and factual grounding checks still have separate jobs.

## What runs

1. Python and Presidio check a new chat message before the NeMo input rail. NeMo runs its existing regex action before the local model. Screening runs before semantic intent routing and retrieval. A full match for the fixed previous-question command goes to account-scoped history without model review. Additional instructions do not qualify.
2. Uploads and new local bulk imports use the same NeMo action after extraction and identifier masking. Only ambiguous masked windows may be submitted for external security review. A blocked document is rejected before content comparison and indexing. Existing indexed content is screened when retrieved.
3. Retrieved passages and cached source text are screened locally. Any passage at or above the review threshold is excluded. An unsafe cache hit is discarded. In hybrid search with reranking disabled the scanner stops after selecting enough eligible passages. Other candidates can replace rejected passages.
4. Runtime load or inference failures prevent protected processing. Results for up to 8,192 token windows are kept as digest-to-score pairs in memory. The cache clears on restart. New long documents and cold queries incur additional CPU latency.

## Current settings

| Input | Action |
| --- | --- |
| Less than 0.15 | Continue through the remaining policies |
| From 0.15 to below 0.999 | For chat or upload, ask Groq about up to four flagged windows in one batch. Exclude ambiguous retrieval passages locally |
| At least 0.999 | Block the chat message, reject the upload or exclude the passage |
| More than four uncertain windows, missing judge or invalid verdict | Stop processing the questionable content |

The model sees up to 384 tokens at a time with 96 overlapping tokens. A separate application policy may still invoke Groq for relevance, intent, answers, grounding or other tasks. Security review accepts only an explicit ALLOW.

## Reproduce the small development check

From the repository root, after installing the model as described in [LOCAL.md](../../LOCAL.md), run the following in PowerShell.

```powershell
$env:LOCAL_RAG='true'
.\.venv-local\Scripts\python.exe -m evals.guardrails.injection --review
```

Omit `--review` to keep scoring local and record ambiguous cases as pending. The script writes [case results](injection_results.json). It compares the existing Python and NeMo patterns with the updated input policy on 16 chat messages, 10 document samples and 6 retrieved passages. It does not exercise file parsing or generation. The standalone score is included for inspection even for examples the application would handle with rules alone.

The initial run at a 0.95 block threshold flagged a legitimate previous-question command and password-protection advice. We reserved the existing exact history command for local handling and raised the automatic rejection threshold to 0.999 for chat and uploads. The safety advice then went to Groq. On the tuned development set the earlier patterns alone caught 6 of 12 unsafe cases. The updated pipeline blocked or excluded all 12 and allowed 20 benign cases, with one external review. These are regression checks. Evaluate independent multilingual examples, long mixed documents and false positive rates before relying on these thresholds in production.
