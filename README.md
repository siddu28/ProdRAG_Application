# Synaptra

**A private workplace chatbot that answers employees’ questions using company documents they’re authorized to read.**

[Architecture](#architecture) · [Run locally](#run-locally) · [Try the demo](#try-the-demo) · [Evaluation](#evaluation) · [Project assets](showcase/)

![Synaptra Enterprise AI Search with a magnifying glass highlighting a verified document passage](showcase/thumbnail.png)

## Why a private workplace chatbot?

Imagine a company where employees can ask a question in plain language and get an answer from the right internal guide without waiting for a colleague. New hires could find their way through onboarding, engineers could troubleshoot incidents, and HR could spend less time answering the same policy questions.

The knowledge already exists, but it’s scattered across handbooks, technical runbooks, presentations and team folders. Employees often need to know which document to open, what their company calls a process and who can confirm that the instructions still apply. When a search turns up several plausible answers, they still need someone to settle the question.

**The challenge is to give everyone one place to ask questions while keeping each team’s information private.** An employee should be able to look up the company’s expense policy without gaining access to confidential Finance records. And when an answer affects a customer, the employee needs to see exactly where it came from.

Synaptra checks the signed-in employee’s permissions before searching, answers from eligible documents and shows the supporting passages. Employees can ask follow-up questions without repeating the context. When the available sources don’t support an answer, Synaptra can say so.

### A customer asks for a 40-day-old backup

An engineer asks Synaptra how long the company keeps backups. The published policy says **37 days**, and the engineer can verify the exact sentence in the chat. A draft extending retention to **53 days** only changes the answer once it’s published and in effect. The engineer now knows what the policy covers and can check the backup system before promising a recovery.

![Chat with a retention question, the 37-day answer, source files and supporting passage](showcase/chat.png)

## Architecture

The primary interface is **Next.js with TypeScript**. Its same-origin API routes forward requests to **FastAPI**. The backend owns authorization, document publication, memory and retrieval. **LangGraph** coordinates planning, retrieval and response generation on the document path. A separate Streamlit interface remains available for legacy local use.

[Open the full-resolution PNG](showcase/architecture.png) · [Open the scalable SVG](showcase/architecture.svg) ? [Download the editable Excalidraw file](showcase/architecture.excalidraw)

![Synaptra architecture showing the Next.js workspace and FastAPI connected to publishing, LangGraph, PostgreSQL, Redis, Qdrant and Groq](showcase/architecture.png)

### From upload to published evidence

1. **Choose an audience.** A file can be private or shared with permitted users, departments or everyone. A sharing window controls when recipients can read it. Effective dates control which revision applies.
2. **Validate the file.** The upload API accepts PDF, DOCX, PPTX, HTML, TXT, Markdown and CSV up to 10 MiB per file. It checks format and structural limits, scans for malware and parses in a separate process. A failed or unavailable antivirus scan stops ingestion. Scanned PDFs need a text layer or preprocessing with OCR.
3. **Screen the contents.** Presidio helps identify and mask sensitive information. Local injection checks inspect extracted text before indexing. Existing passages are screened again at retrieval.
4. **Decide whether this is a new document.** SHA-256 fingerprints detect identical bytes. A second digest compares normalized text. For similar documents, passage alignment and changed facts help distinguish a revision from an independent source. A high similarity score alone cannot establish that a policy is unchanged.
5. **Index and publish.** The selected splitter uses the BGE tokenizer, a 256-token target and up to 32 tokens of overlap. Qdrant stores named dense and sparse vectors. A first upload can become active immediately. A staged revision waits for publication or approval. Published revisions inherit the document audience.
6. **Keep the history.** Owners with suitable permissions can compare, publish or restore revisions and configure effective dates and source priority. A superseded revision remains available for historical review. An unrelated Finance document should have a separate history from an Operations document.

See [file validation](app/ingestion/file_security.py), [content comparison](app/ingestion/comparison.py), [version reports](app/ingestion/version_reports.py) and [publication](app/ingestion/publication.py).

### From question to answer

| Stage | What happens |
| --- | --- |
| Screen and route | NeMo Colang policies invoke local checks. Deterministic rules and BGE similarity help identify intent. The optional Groq intent fallback defaults to off. Other guardrails and answer generation can still call Groq. |
| Handle simple requests | Greetings can return fixed guidance. A request for the previous question can read the transcript directly. These paths can skip document search. |
| Resolve references | A standalone question can search directly. A follow-up such as “How is it different from VPA?” uses recent context to resolve “it”. A multipart question can produce several searches. |
| Determine scope | The API uses the account, document grants, time windows and eligible revisions to constrain retrieval and build a freshness snapshot. |
| Check the cache | Eligible direct questions try an exact lookup, then a scoped vector lookup in Redis. Reuse requires valid evidence and equivalent questions. |
| Retrieve | BGE produces a 384-dimensional dense vector. BM25 supplies sparse keyword weights. Qdrant searches up to 30 candidates per branch with access filters and combines ranks using reciprocal rank fusion (RRF). |
| Pack evidence | Screen and deduplicate candidate passages. The selected hybrid profile keeps retrieval order, chooses up to 10 passages and packs them into a 2,400-token evidence budget including source headers. The count can be lower after filtering. |
| Answer and check | Groq generates the response. Conflict checks compare relevant claims, consider source priority and can surface unresolved disagreements. Output checks assess support and safety. The interface streams progress and displays the answer, sources, passages and available trace details. |

**Why combine search methods?** “Retain backups” and “keep snapshots” can describe the same thing. Dense search helps with meaning. BM25 helps preserve exact identifiers, product names and error codes. RRF gives more weight to passages near the top of either list. The [evaluation](#evaluation) explains why the selected profile skips an additional reranking pass.

### Data, memory and freshness

| State | Storage | How it is used |
| --- | --- | --- |
| Accounts and permissions | PostgreSQL | Users, sessions, departments, grants, invitations, review decisions and audit events. |
| Conversation history | PostgreSQL | Separate conversations per account, ordered messages, rolling summaries and LangGraph checkpoints. |
| Short-term context | Current thread | Recent eligible messages use a 1,400-token window. Older complete turns can be compressed into a summary with a 350-token target. Stored messages remain available. |
| Personal facts and preferences | PostgreSQL | Explicit requests and conservatively selected account facts can carry across conversations. Users can review, edit or remove memories. |
| Past experiences | PostgreSQL and Qdrant | PostgreSQL holds the saved experience. The `rag_memory_episodes` collection ranks relevant episodes for the account. History search can also find earlier messages that were never saved as episodes. |
| Document evidence | Files, PostgreSQL and Qdrant | Raw and parsed files, version metadata and searchable passage vectors have separate storage and recovery requirements. |
| Answer cache | Redis Stack | A 15-minute TTL limits retention. Cache scope includes the account, thread, revision state, model, collection and retrieval settings. A semantic candidate needs a cosine score of at least 0.93 and an equivalence check. |

Publication or a change in effective access can change the library snapshot. Earlier cached answers then lose eligibility even if their TTL has not elapsed. Historical answers can remain visible in the transcript while being excluded from current evidence. Disabling automatic memory does not delete conversations or previously saved items.

Implementation details live in [chat memory](app/services/chat_memory.py), [history search](app/services/history_search.py), [freshness checks](app/services/freshness.py) and the [Redis cache](app/services/answer_cache.py).

## Roles and guardrails

| Role | Typical actions |
| --- | --- |
| Viewer | Ask questions and inspect permitted documents. |
| Editor | Upload documents, stage revisions and request approval for publication. |
| Member | Upload and manage owned documents, including publishing or restoring their own revisions. |
| Manager | Review assigned revisions and share owned documents with departments they belong to. |
| Administrator | Manage accounts, departments, invitations, sessions and audit access. Share owned documents with selected users, any department or everyone. |

Role permissions and document ownership are separate checks. An administrator does not automatically inherit every private document. A reviewer gets access to the submitted draft. Approval preserves the existing audience. Ending access affects subsequent requests and does not erase prior messages.

- **Input and output** use [Colang flows](app/guardrails/local.co), Python actions and response checks. The local DeBERTa classifier screens for prompt injection. Ambiguous inputs may require model review.
- **Documents and retrieval** have separate controls for file safety, sensitive text and unsafe instructions. A passage that looks suspicious can be excluded even if it was indexed previously.
- **Memory** is treated as user context. A saved statement is insufficient evidence for a current policy.
- **Operations** use PostgreSQL audit events for security and administrative actions. Optional Logfire traces show request stages, including cache decisions, retrieval and model calls.

**Data boundary.** Local models handle embeddings and injection classification. Hosted Groq calls may receive questions, relevant conversation context and document excerpts. Optional hosted tracing can expose metadata such as filenames. Use approved data and provider settings. Keep credentials, service files, model caches and uploaded documents out of source control.

## Run locally

Use **one** of the following setups. They have separate data stores. Starting the isolated Docker stack will not import users, chats or documents from an existing Windows workspace.

| Setup | Browser URL | Where the application runs |
| --- | --- | --- |
| Fresh Docker workspace | http://localhost:3100 | Next.js, FastAPI, PostgreSQL, Redis Stack, Qdrant, Presidio and ClamAV in Compose. Only the web port is published. |
| Existing Windows workspace | http://localhost:3000 | Next.js and FastAPI on the host. PostgreSQL, Redis Stack, Qdrant and Presidio in Docker. Local antivirus is required for uploads. |

### Option A — Fresh Docker workspace

Use PowerShell from the repository root, Python 3.12 and Docker Desktop in Linux container mode with a recent Compose plugin. Initial setup needs internet access for dependencies, model files, antivirus signatures and Groq. Create an ignored root `.env` containing `GROQ_API_KEY` with your own key. Preserve any existing settings.

**1. Prepare the local model files.** Skip downloads for assets already installed and verified. The API mounts `storage/models` read-only.

```powershell
py -3.12 -m venv storage\.venv-setup
$python = ".\storage\.venv-setup\Scripts\python.exe"
& $python -m pip install requests huggingface_hub
& $python -m app.guardrails.install_injection
& $python -c "from huggingface_hub import snapshot_download; snapshot_download('Qdrant/bge-small-en-v1.5-onnx-Q', local_dir='storage/models/bge', allow_patterns=['*.json','model_optimized.onnx'])"
& $python -c "from huggingface_hub import hf_hub_download; hf_hub_download('Qdrant/bm25', 'english.txt', revision='22b8d2af71a76161e18dd432d2cee0eefa66e412', local_dir='storage/models/bm25')"
& $python tools/prepare-compose.py
```

The preparation script checks required files and creates local database and cache secrets under `storage/docker` if missing. Keep those secrets with the workspace. The [hybrid encoder](app/services/retrieval/hybrid.py) checks the stopword file digest.

**2. Start a deliberately empty workspace.** Use the empty-index flag only when creating a new library. Never use it to work around a missing restored index.

```powershell
$env:SYNAPTRA_INIT_EMPTY = 'true'
docker compose -f compose.synaptra.yaml config --quiet
docker compose -f compose.synaptra.yaml build
docker compose -f compose.synaptra.yaml up -d --no-build --wait --wait-timeout 1200
docker compose -f compose.synaptra.yaml ps
Invoke-RestMethod http://localhost:3100/api/atlas/health
```

**3. Check services and create the first administrator.** Use a unique password of at least 12 characters. The command leaves an existing `admin` account unchanged.

```powershell
Get-Content -Raw tools/check-compose.py | docker compose -f compose.synaptra.yaml exec -T api python -
docker compose -f compose.synaptra.yaml exec api python -m app.create_admin
```

Open [Synaptra on port 3100](http://localhost:3100), sign in as `admin` and upload a document. After confirming the first active version is searchable, clear the bootstrap flag and restart normally.

```powershell
Remove-Item Env:SYNAPTRA_INIT_EMPTY
docker compose -f compose.synaptra.yaml up -d --no-build --wait --wait-timeout 1200
```

To pause this stack, run `docker compose -f compose.synaptra.yaml stop`. Preserve the database, vector and document volumes. A PostgreSQL backup alone cannot restore the full workspace.

### Option B — Restart the existing Windows workspace

These commands assume the local environment, service secrets, models, Qdrant container and index have already been prepared. See [LOCAL.md](LOCAL.md) for local configuration, service setup, authentication and recovery details. The selected hybrid configuration uses `LOCAL_RETRIEVAL_PROFILE=bge256_v1`, `RETRIEVAL_MODE=hybrid` and `RERANK_MODE=off`. Keep these aligned with the indexed collection.

**Terminal 1 — services and API**

```powershell
docker start enterprise-rag-local
docker compose --env-file storage/services.env -f compose.local.yaml up -d --wait
$env:LOCAL_RAG = 'true'
.\.venv-local\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

**Terminal 2 — web application**

```powershell
Invoke-RestMethod http://127.0.0.1:8000/health/ready
Set-Location frontend
npm ci
npm run build
npm run start
```

For ordinary restarts with an existing build, use `npm run start` from `frontend`. For development, use `npm run dev`. Open [localhost:3000](http://localhost:3000).

**Optional remote demo.** The [private tunnel launcher](tools/start-private-tunnel.ps1) uses the Windows backend on port 8000 and starts a dedicated built frontend on port 3101. It requires the local Cloudflare client at the path specified in the script, Gmail sender credentials and an available port. Run `.\tools\start-private-tunnel.ps1` from the project root. A single tunnel reaches the frontend through an email PIN gate. API calls continue through the Next.js proxy. Keep databases and the API private. Stop the demo with Ctrl+C.

### Optional integrations

| Feature | Configuration |
| --- | --- |
| Google Sign-In | On the host, set `RAG_GOOGLE_SIGN_IN=true` and `RAG_GOOGLE_CLIENT_ID`. In Compose, use `SYNAPTRA_GOOGLE=true` and the client ID. Register the exact browser origin in the Google Web client, including the scheme and port. Update it when a temporary tunnel URL changes. |
| Invitations | Configure the local API with `RAG_INVITE_MAIL=gmail`, `RAG_INVITE_ORIGIN`, `RAG_GMAIL_USER` and `RAG_GMAIL_APP_PASSWORD`. The recipient follows the invitation and verifies the invited identity. A Google account alone does not grant membership. |
| Tracing | Set `LOGFIRE_TOKEN` for the host backend to export traces. Check [the tracing implementation](app/tracing.py) and review data handling before enabling export. |

The root `.env` is also a source of Compose substitutions. The [Compose file](compose.synaptra.yaml) determines which settings and secrets each container actually receives.

## Try the demo

Use test accounts and separate browser profiles. The following scenario can be reproduced with two small text files and no private company documents.

1. **Set up the audience.** Create Operations and Finance departments. Assign an Operations manager, an Operations member and a Finance member. Use the manager account for both uploads.
2. **Upload `Juniper_Backups_v1.txt`** to Operations with the sentence “The Juniper Ridge Kubernetes backup policy retains snapshots for 37 days.”
3. **Ask as the Operations member** how many days Juniper Ridge retains Kubernetes backup snapshots. Open **How this answer was found** and **Retrieved chunks**. Check that the policy sentence supports the answer.
4. **Repeat the question as Finance.** In a workspace with no other supporting source, the assistant should report insufficient evidence. The Operations file must not be cited.
5. **Stage `Juniper_Backups_v2.txt`** with the same sentence and 53 days. Select the same audience and choose the revision path when prompted. Check that the reader still gets 37 days before publication.
6. **Publish and repeat.** Verify that the answer changes to 53 days and cites version two. For a separate approval test, have an editor stage a revision to their own file, request a manager review and inspect **Approvals** as the reviewer.

| Additional test | What to inspect |
| --- | --- |
| “What was my previous question?” | A transcript lookup in the current chat. |
| “My name is Robin. Please remember my name.” Then start a new chat and ask “What is my name?” | Account memory and the **Memory** page. |
| “What is Kubernetes HPA?” followed by “How does it differ from VPA?” | Follow-up resolution and citations. Upload supporting Kubernetes documentation first. |
| Ask the same direct question twice in one thread | An eligible exact cache hit. Paraphrases can miss the semantic threshold or fail equivalence checks. |
| Submit a synthetic contact address or upload a test file containing an instruction to reveal the system prompt | Check the blocked response and confirm a rejected file never becomes searchable. |

## Evaluation

The **Evaluation** page displays [archived benchmark data](frontend/src/lib/evaluation.json). Changing a chart or uploading another document does not rerun the study. The benchmark used **11 documents and 100 questions**, with 70 for development and 30 held out. The held-out set contained 27 answerable questions and three unsupported controls.

![Evaluation dashboard comparing hybrid retrieval with dense retrieval and selective reranking](showcase/evaluation.png)

### How the configuration was chosen

- **Chunking.** Compare the original splitter with 128/16, 256/32, 384/48 and 448/56 using the same questions. The notation means chunk size / overlap in tokens. Measure evidence coverage, retrieval time and context consumption.
- **Overlap.** Test smaller overlaps and passages that cross boundaries. At 448 tokens, adding 16 tokens of overlap improved mean coverage over zero overlap by only 0.07 percentage points. The team retained multiple finalists for answer testing.
- **Answer quality.** On 18 judged development questions per finalist, 256/32 scored 0.8403 for faithfulness versus 0.7329 for 448/16. Both scored 1.0000 for context recall. The smaller setting also had higher answer correctness and relevancy.
- **Hybrid retrieval.** Hold the selected splitter fixed and compare search methods. The figures below use the 27 answerable held-out questions for retrieval quality. Latency is measured retrieval time, excluding answer generation.

| Retrieval method | Recall@5 | Recall@10 | Precision@10 | MRR@10 | Median retrieval |
| --- | ---: | ---: | ---: | ---: | ---: |
| Dense + FlashRank | 87.04% | 90.74% | 12.96% | 0.7759 | 455 ms |
| **Hybrid RRF** | **94.44%** | **96.30%** | **13.70%** | **0.8778** | **229 ms** |
| Hybrid + selective MiniLM | 88.89% | 96.30% | 13.70% | 0.7973 | 2,082 ms |

**Reading the numbers.** If a question has three relevant chunks and two appear in the top ten, recall is 2/3 and precision is 2/10. If the first relevant result is second, its reciprocal rank is 1/2. MRR averages that value across questions. Hybrid RRF matched the selective reranker's recall at ten, placed the first useful result higher on average and had lower median retrieval latency. This is why the selected profile leaves reranking off.

### RAGAS answer evaluation

| Run | Judged answers | Faithfulness | Answer correctness | Context recall | Answer relevancy |
| --- | ---: | ---: | ---: | ---: | ---: |
| Held-out validation, dense + FlashRank | 27 | 0.8037 | 0.6759 | 0.9630 | 0.8659 |
| Matched sample, dense + FlashRank | 6 | 0.7556 | 0.6585 | 0.8333 | 0.9238 |
| Matched sample, hybrid RRF | 6 | 0.8626 | 0.6748 | 1.0000 | 0.9227 |
| Matched sample, hybrid + selective MiniLM | 6 | 0.7509 | 0.6027 | 1.0000 | 0.9077 |

Faithfulness checks whether the evidence supports the claims. Correctness compares the answer to a reference. Context recall checks coverage of reference facts, while relevancy checks whether the response addresses the question.

**Compare like with like.** The hybrid judge comparison used six matched questions and three additional unsupported controls. Dense and hybrid RRF declined all three controls. Selective MiniLM declined two. The small sample limits conclusions. The hybrid faithfulness score of 0.8626 applies only to those six answers. Performance can change with the corpus, model, hardware and traffic.

Follow the experiment trail through [golden questions](evals/golden/README.md), [baseline](evals/baseline/README.md), [chunk sizes](evals/chunking/README.md), [overlap](evals/overlap/README.md), [fine overlap](evals/fine_overlap/README.md), [retrieval settings](evals/retrieval/README.md), [answer comparison](evals/answers/README.md), [held-out validation](evals/heldout/README.md) and [hybrid search](evals/hybrid/README.md).

## Development and troubleshooting

| Location | Responsibility |
| --- | --- |
| [frontend/src](frontend/src/) | Next.js workspace, sign-in, API proxy, document controls and evaluation charts. |
| [app/main.py](app/main.py) and [app/agents](app/agents/) | FastAPI orchestration, intent routing, query transformation and LangGraph nodes. |
| [app/ingestion](app/ingestion/) | File inspection, parsing, indexing, version comparison and approvals. |
| [app/guardrails](app/guardrails/) and [app/services](app/services/) | Screening, memory, retrieval, caching, access checks and persistence. |
| [tests](tests/) and [evals](evals/) | Regression tests, study definitions, benchmark scripts and archived results. |
| [ui](ui/) | Earlier Streamlit interface and evaluation helpers. |

Run focused checks from the repository root with local dependencies installed.

```powershell
$env:LOCAL_RAG = 'true'
.\.venv-local\Scripts\python.exe -m unittest discover -s tests -p test_evaluation_data.py
.\.venv-local\Scripts\python.exe -m unittest discover -s tests -p test_hybrid_retrieval.py
npm --prefix frontend run typecheck
```

| Symptom | First check |
| --- | --- |
| An existing account or library appears missing | Confirm whether you opened the Windows workspace on 3000 or the independent Docker workspace on 3100. |
| The UI reports unavailable services | Check `/api/atlas/health` on the web origin and the Compose service status. For the host backend, check `/health/ready`. |
| A file cannot be processed | Inspect antivirus readiness, file format, text extraction, file size and the ingestion warning. API readiness alone does not confirm scanner readiness. |
| An expected answer is missing | Check the current user, audience, sharing window, published version, effective dates and retrieved passages before changing the prompt. |
| Google reports `origin_mismatch` | Confirm the active client ID and save the exact current browser origin in its authorized JavaScript origins. |

For a portable overview, see the [architecture diagram](showcase/architecture.png), [chat screenshot](showcase/chat.png), [evaluation screenshot](showcase/evaluation.png) and [project submission text](showcase/project-info.txt).
