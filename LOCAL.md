# Local chat on Windows

## Privacy service and NeMo policies

The local API now requires the Presidio service and NeMo Guardrails. Install requirements-local.txt and start the scanner before using chat or uploading files. The fresh setup Compose command below also starts this service. To add just the scanner to an existing installation, run

```powershell
uv pip install --python .venv-local/Scripts/python.exe -r requirements-local.txt
docker compose --env-file storage/services.env -f compose.local.yaml up -d --build --wait presidio
Invoke-RestMethod http://127.0.0.1:5305/health
.\.venv-local\Scripts\python.exe -m evals.transform.framework_checks
```

Read the [guardrails interview guide](docs/Guardrails-interview-guide.md) for the threat model, policy decisions and tests. Presidio masks selected identifiers in new private uploads before indexing. Accepted original files still reside in storage/raw. Existing documents, conversations and memories are not rewritten. NeMo runs the Colang 1.0 subflows in app/guardrails/local.co. The file app/guardrails/local_rails.yml selects the flows and supplies their regex patterns. Restart the API after editing either file.

Open http://127.0.0.1:8501 while the servers are running. The Qdrant dashboard is at http://127.0.0.1:6333/dashboard.

The local profile uses Groq directly for intent filtering, planning and answers. Groq receives questions, conversation history and relevant document excerpts. PostgreSQL stores accounts, conversations and LangGraph checkpoints. Set LOGFIRE_TOKEN for hosted traces under enterprise-ingestion and enterprise-rag. Filenames and processing metadata appear in traces. Do not share the token.

## Local question routing

Common greetings, thanks and simple entertainment requests receive a fixed document-help message. Local rules and BGE similarity identify short social messages. Recognized memory commands use account data directly.

“Have we previously discussed fixing pod issues?” searches the signed-in user's existing PostgreSQL transcripts, including cached questions and exchanges without a saved episode. Add “in this chat” or “in another chat” to narrow the search. “What did we discuss last time?” shows recent user messages from the latest other chat with eligible messages. Blocked requests, assistant guidance and history lookups are excluded.

PostgreSQL compares English word stems across prior user messages. Local BGE embeddings rank up to 80 distinct candidates for a topic search. Up to five matches link to their original chats. History search uses no Groq calls and creates no extra vector collection. Turning off automatic memory saving leaves the transcript searchable. Deleting a conversation removes it from future transcript searches. Prior replies quoting it and separately saved memories remain until removed.

Other inputs go through the Groq guard. A standalone document question skips planning. A follow-up uses the planner to resolve references. A multi-part question can generate up to three searches. Results are reranked per search and interleaved before duplicate removal and context packing. A planner response of `CONVERSATIONAL` cannot suppress search on these routes. Redis is checked for eligible standalone questions. Exact hits still run the guard, and semantic matches may also require an equivalence check.

## Local retrieval and rollback

The active setting lives in `storage/retrieval.env` on this machine. Shell variables, `.env` and `storage/services.env` take precedence. With no setting the application defaults to legacy.

| LOCAL_RETRIEVAL_PROFILE | Qdrant collection | Recursive chunk target / overlap | Candidates per search | Final limit |
| --- | --- | --- | --- | --- |
| bge256_v1 | enterprise_rag_local_bge256_v1 | 256 / 32 BGE tokens | 30 | 10 passages within 2,400 BGE tokens |
| legacy | enterprise_rag_local | 1,000 / 120 characters | 15 | 5 passages |

The BGE budget includes source headers. The final passage can be clipped. The token profile stores parsed files under `storage/processed/bge256_v1`. Both profiles share originals in `storage/raw`. Each collection has its own Redis exact keys and semantic search scope. Old entries expire after 15 minutes.

### Hybrid retrieval trial

The local API reads the following settings from `storage/retrieval.env` on startup. Existing process environment variables take priority.

```dotenv
LOCAL_RETRIEVAL_PROFILE=bge256_v1
RETRIEVAL_MODE=hybrid
RERANK_MODE=off
```

On a new machine, prepare the dense bge256_v1 library first. Place the [English BM25 stopwords](https://huggingface.co/Qdrant/bm25/resolve/main/english.txt) at `storage/models/bm25/english.txt` with the original line endings. Run `python -m app.ingestion.stage_hybrid` with LOCAL_RAG=true in the local environment before enabling hybrid. This copies the live dense library, validates ID, payload and vector parity and only verifies an existing target. The trial collection is `enterprise_rag_local_bge256_hybrid_v1`. The BM25 average length stays pinned to the Phase 2 corpus value so new uploads use the same normalization. Qdrant computes IDF over the collection.

The API requests up to 30 candidates per branch with the same account visibility filter, then Qdrant fuses them using native RRF. Logfire shows BM25 encoding, the combined search and the reranking decision. Queries without lexical terms use dense retrieval. Passage safety checks precede reranking. Up to ten chunks fit within 2,400 BGE tokens. Without a TinyBERT score, the app requests a grounding review for substantive answers. This can increase Groq calls.

Set RERANK_MODE to off, tiny (FlashRank), mini (MiniLM-L6) or selective (MiniLM when branch leaders differ). Hybrid reranking uses up to 20 screened candidates. Selective mode requests the two leaders separately. MiniLM uses the local model files described in evals/hybrid/phase4.md and falls back to retrieval order on model failure.

**Rollback**. Set RETRIEVAL_MODE=dense and restart FastAPI to use the previous dense collection and FlashRank. Hybrid uploads write both indexes. These writes are sequential. Retry a failed upload and verify parity before switching. Dense-only uploads during rollback need reconciliation before re-enabling hybrid. Collection and reranking mode isolate cache entries. The older legacy profile is independent and does not receive these uploads.

For a first migration from an existing legacy library, pause uploads and run the following in a separate PowerShell window. The command checks legacy metadata, rebuilds from originals, verifies the new points and refuses to overwrite an existing target. Do not rerun on this already migrated machine.

```powershell
$env:LOCAL_RAG = 'true'
$env:LOCAL_RETRIEVAL_PROFILE = 'bge256_v1'
.\.venv-local\Scripts\python.exe -m app.ingestion.stage_index
```

Test the candidate in that shell before saving the profile and restarting the main API.

In Logfire, expand **Local intent router** to inspect the initial decision. The top-level question span records whether retrieval ran, the number of document chunks and recalled episodes, and the cache outcome. A cached answer may have chunks even when no new retrieval ran.

## Accounts and stored messages

Choose Create account with a username and a password of at least 12 characters. The local browser uses a one-time login ticket, an HttpOnly SameSite=Strict cookie and a PostgreSQL session expiring after 24 hours. Refresh restores the selected chat from the chat UUID in the URL after ownership validation. Signing out revokes the session. Keep the local HTTP services bound to localhost on the default ports. Use the same hostname throughout. The sample library is shared. Uploads belong to the signed-in account.

### Inspect one row per account

Under public → Views, open `user_conversations` for chat counts and a JSON array of chat IDs, titles and timestamps, or `user_sessions` for active login counts and expiration times. Each view includes accounts with zero entries. The underlying tables keep separate conversations and logins. Streamlit creates a chat on first submission. Expired sessions are removed at startup and on login. If you have multiple sessions, expand the session count in the sidebar to sign out the others.

### Short-term and long-term memory

**Manage memories → Save memories automatically** defaults to on per account. English rules save introductions, roles and preferences. Reports of a successful fix, failed attempt or project decision can trigger one background Groq extraction after commit. The worker checks up to two prior turns in the same chat and validates quoted evidence against the transcript. General document answers no longer become episodes just because they are long. Use Save as experience for manual capture.

PostgreSQL stores the original user report, topic, action, status and source message ID in user_memories.episode_data (JSONB), alongside the display text in body. Legacy and manual memories keep their existing text. Near-duplicate checks compare the last 30 structured episodes for that account. Ask "Show my saved experiences" or reopen Manage memories after processing. The Logfire span "Review episodic memory" tracks the decision and the nested model call. Background work is best effort. A full queue, interrupted process, unavailable model or ambiguous evidence can leave a message in the transcript without a saved episode. Turning off automatic saving keeps existing memories and manual controls. No backfill runs.

Try “I prefer Python examples.” and “We fixed the Redis timeout by restarting the worker.” Then start a new conversation and ask “What are my preferences?” and “Have we discussed Redis before?”

Each chat keeps its transcript in messages (text and JSONB) and LangGraph checkpoints. At the next turn, older exchanges outside a 1,400-token window roll into conversation_summaries (text, up to 350 tokens, with through_id marking the last summarized message). Budgets use the local BGE tokenizer. Groq generates summaries, with a local extractive fallback. Summaries can omit details.

Explicit requests such as “Remember that I prefer short Python examples” save a fact for the signed-in account. Other supported introductions and preferences offer a Save to memory button. On first access, a prior explicit name request is imported once. Use Manage memories to review, change or forget facts. Save as experience captures up to 600 characters of the question and 2,400 of the answer. The full saved text lives in PostgreSQL user_memories. Qdrant rag_memory_episodes holds a 384-dimensional BGE vector with a hashed owner tag and the same UUID. Retrieval uses up to two matches. Account facts and selected experiences may be sent to Groq as context. Deleting a conversation keeps saved memories. Forgetting a memory keeps original chat records.

```sql
SELECT kind, body, updated_at FROM user_memories WHERE user_id = (SELECT id FROM users WHERE username = 'siddu');
SELECT conversation_id, through_id, summary FROM conversation_summaries
WHERE conversation_id IN (SELECT id FROM conversations WHERE user_id = (SELECT id FROM users WHERE username = 'siddu'));
```

Open a conversation and enable **View stored messages** to inspect your records. Deleting a chat removes its transcript and checkpoints. Uploaded documents remain available. API clients need a bearer token from POST /auth/login. Create a thread with POST /conversations and use its id as thread_id when calling /query or /query/stream.

### Inspect PostgreSQL as administrator

Run this in PowerShell to view messages across all accounts. Keep the output private.

```powershell
docker exec -it enterprise-rag-postgres psql -U rag -d enterprise_rag
```

```sql
SELECT username, title, role, content, created_at, cache_hit
FROM public.chat_history
ORDER BY message_id DESC LIMIT 20;
```

For pgAdmin or DBeaver connect to 127.0.0.1 on port 55432 with database enterprise_rag and user rag. The password is RAG_PG_PASSWORD in storage/services.env. Keep this ignored file and the pgdata Docker volume together. Tables messages and conversations contain the transcript and metadata. LangGraph uses checkpoints, checkpoint_writes and checkpoint_blobs.

### Redis cache

Redis Stack on 127.0.0.1 port 6379 caches eligible answers for 15 minutes. Matches are scoped by account, conversation, model and uploaded document revision. Semantic hits use BGE cosine similarity of at least 0.93 followed by a Groq equivalence check. Guardrails run first. Redis outages fall back to normal retrieval. Set USE_SEMANTIC_CACHE=false to disable it.

Editing account memories changes the cache version and invalidates stored answers. On a Groq rate limit the local client tries the configured model (default GPT-OSS 20B), GPT-OSS 120B, then Qwen 3.8 27B on the same account. Each rate-limited model is skipped until its retry deadline. If all are limited, the chat shows the earliest retry delay. Resubmit the question after that delay. The local chat profile does not run the separate RAGAS evaluation suite.

## Restart after shutdown

Start Docker Desktop. From the project root, in PowerShell, use the existing environment and Docker volume.

```powershell
docker start enterprise-rag-local
docker compose --env-file storage/services.env -f compose.local.yaml up -d --wait
$env:LOCAL_RAG = 'true'
.\.venv-local\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

In a second PowerShell window from the same directory, run

```powershell
$env:LOCAL_RAG = 'true'
$env:BACKEND_URL = 'http://127.0.0.1:8000'
.\.venv-local\Scripts\python.exe -m streamlit run ui/app.py --server.address 127.0.0.1 --server.port 8501 --browser.gatherUsageStats false
```

## Fresh setup only

Provide GROQ_API_KEY in .env. LOCAL_GROQ_MODEL defaults to openai/gpt-oss-20b. Keep DATA/true_data and the two sample PDFs under DATA/noisy_data. Run these commands before starting the servers on a new machine.

```powershell
uv venv .venv-local --python 3.12
uv pip install --python .venv-local/Scripts/python.exe -r requirements-local.txt
.\.venv-local\Scripts\python.exe init_local.py
docker compose --env-file storage/services.env -f compose.local.yaml up -d --wait
docker run -d --name enterprise-rag-local -p 127.0.0.1:6333:6333 -v enterprise-rag-local-data:/qdrant/storage qdrant/qdrant:v1.15.5
$env:LOCAL_RAG = 'true'
.\.venv-local\Scripts\python.exe -c "from huggingface_hub import snapshot_download; snapshot_download('Qdrant/bge-small-en-v1.5-onnx-Q', local_dir='storage/models/bge', allow_patterns=['*.json','model_optimized.onnx'])"
.\.venv-local\Scripts\python.exe -m app.ingestion.processor --sample
```

The sample command upserts the true files, Intel 5-Level Paging revision 1.1 and A NUMA API for Linux into the active collection. It preserves unrelated points. The PDF loader reads embedded text only. Parsed chunks are in storage/processed.
