# Local chat on Windows

Open http://127.0.0.1:8501 while the servers are running. The Qdrant dashboard is at http://127.0.0.1:6333/dashboard.

The local profile uses Groq directly for intent filtering, planning and answers. Groq receives questions, conversation history and relevant document excerpts. PostgreSQL stores accounts, conversations and LangGraph checkpoints. Set LOGFIRE_TOKEN for hosted traces under enterprise-ingestion and enterprise-rag. Filenames and processing metadata appear in traces. Do not share the token.

## Accounts and stored messages

Choose Create account with a username and a password of at least 12 characters. Sign back in after browser refresh. Bearer sessions expire after 24 hours. Signing out revokes the current token. The sample library is shared. Uploads belong to the signed-in account. Earlier anonymous conversations are not imported. Keep these development services on localhost.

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

The complete transcript stays in PostgreSQL. The prompt includes up to 5,000 characters of recent history for the selected conversation. On a Groq rate limit the local client temporarily falls back from GPT-OSS 20B to GPT-OSS 120B on the same account. The local chat profile does not run the separate RAGAS evaluation suite.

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

The sample command upserts the true files, Intel 5-Level Paging revision 1.1 and A NUMA API for Linux into enterprise_rag_local. It preserves unrelated points. The PDF loader reads embedded text only. Parsed chunks are in storage/processed.
