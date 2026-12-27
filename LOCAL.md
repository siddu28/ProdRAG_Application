# Local chat on Windows

Open http://127.0.0.1:8501 while the servers are running. The Qdrant dashboard is at http://127.0.0.1:6333/dashboard.

The local profile uses Groq directly for intent filtering, planning and answers. Groq receives questions, conversation history and relevant document excerpts. The profile uses an in-memory checkpointer. Set LOGFIRE_TOKEN for hosted traces under enterprise-ingestion and enterprise-rag. Filenames and processing metadata appear in traces. Do not share the token.

The local cache keeps up to 256 answers for 15 minutes, per backend process. Matches require the same session and conversation. Uploads invalidate that session's cache. Set USE_SEMANTIC_CACHE=false to disable it. Refreshing the browser can start a new session. The sidebar deletes chat checkpoints, while files and vectors remain on disk. All sessions can search the original sample library. Uploads are filtered by session, without production authentication. Keep the services bound to localhost.

The local chat profile does not run the separate RAGAS evaluation suite.

## Restart after shutdown

Start Docker Desktop. From the project root, in PowerShell, use the existing environment and Docker volume.

```powershell
docker start enterprise-rag-local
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
docker run -d --name enterprise-rag-local -p 127.0.0.1:6333:6333 -v enterprise-rag-local-data:/qdrant/storage qdrant/qdrant:v1.15.5
$env:LOCAL_RAG = 'true'
.\.venv-local\Scripts\python.exe -c "from huggingface_hub import snapshot_download; snapshot_download('Qdrant/bge-small-en-v1.5-onnx-Q', local_dir='storage/models/bge', allow_patterns=['*.json','model_optimized.onnx'])"
.\.venv-local\Scripts\python.exe -m app.ingestion.processor --sample
```

The sample command upserts the true files, Intel 5-Level Paging revision 1.1 and A NUMA API for Linux into enterprise_rag_local. It preserves unrelated points. The PDF loader reads embedded text only. Parsed chunks are in storage/processed.
