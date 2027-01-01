# Local chat on Windows

## Email invitations (Phase 9.5.1)

Start the local inbox with the command below. The web inbox and SMTP listener
bind only to loopback. Mailpit captures mail for testing on this machine.

```powershell
docker compose --env-file storage/services.env -f compose.local.yaml up -d mailpit
```

1. Sign in at [Synaptra](http://localhost:3000). In **Administration → Invitations**, create an invitation. Reissue any pending invitations created before email delivery was added.
2. Open [Mailpit](http://localhost:8025) and choose the latest message for the address. To keep the admin session separate, open the invitation in a private browser window on this machine.
3. Select **Review invitation**. Sign in using the exact Google address, check the role and department, and click **Accept invitation** within five minutes of verification. To retry after refreshing, reopen the original email.
4. Check that the invitation is accepted. Reissuing or revoking an invitation invalidates the previous link. A delivery failure requires reissuing after SMTP is restored. Existing accounts keep their usual sign-in methods.

Only the recipient with the matching Google identity can review and accept.
The link uses a random token in the URL fragment, removed on page load. The
database saves its digest and a short-lived confirmation digest in
`invitation_delivery`. Opening the page does not grant access. Only the final
POST creates the user, assigns the department, consumes the link and issues a
session in one transaction. Never publish Mailpit or share invitation links.

Local mode defaults to `RAG_INVITE_MAIL=local` and
`RAG_INVITE_ORIGIN=http://localhost:3000`. For future Gmail SMTP delivery,
configure an externally reachable HTTPS origin with matching Google OAuth
origins, then set `RAG_INVITE_MAIL=gmail`, `RAG_INVITE_ORIGIN`,
`RAG_GMAIL_USER` and `RAG_GMAIL_APP_PASSWORD` on the backend. Keep credentials
out of source control. Restart the backend after changes. Gmail uses SMTP
over TLS on port 465. Production rejects the local mail transport.

## Google sign-in in Next.js (Phase 9.5)

Use [http://localhost:3000](http://localhost:3000) for Google sign-in. The OAuth
Web client must allow this exact JavaScript origin. The browser stores separate
cookies for localhost and 127.0.0.1. Set `RAG_GOOGLE_SIGN_IN=true` and
`RAG_GOOGLE_CLIENT_ID` in the root local environment and restart FastAPI.
The frontend reads availability through the health endpoint. Setting the flag
to false and restarting FastAPI hides the sign-in button.

- **Existing account** — Sign in with your password, open **My account → Sign-in methods → Link Google account**, choose your Google account and confirm with your Synaptra password. Sign out and select **Continue with Google** to verify the same workspace opens. Do not invite yourself first.
- **New account** — Use the email invitation flow above. Ordinary Google sign-in cannot accept an invitation.
- **Manage invitations** — Filter by status, revoke a pending invitation or reissue the latest unaccepted invitation. If a Google address has a pending invitation, resolve it before linking that address to an existing account.

Local password signup is off by default. Only opt in with
`RAG_ALLOW_REGISTRATION=true` for isolated testing. If the Google project is in testing mode,
add eligible Google accounts to the project's test audience as needed.

The browser test fixture uses temporary database tables and a simulated Google
credential. Run `frontend/tests/auth_check.py` after building Next.js to test the
UI and proxy. A real Google identity must still be tested separately.

## Existing account linking (Phase 9.4)

These FastAPI routes use the signed-in user's bearer session. The Next.js
integration must enforce same-origin requests and keep tokens and challenge
cookies out of browser JavaScript and logs.

| Endpoint | Contract |
| --- | --- |
| GET `/auth/identities` | Returns `has_password`, `google_enabled`, `google_email` and `linked_at` for the current account. |
| POST `/auth/google/link/challenge` | Returns the Google Web client ID and a five-minute nonce. Relay the distinct HttpOnly `synaptra_google_link` cookie through the proxy. |
| POST `/auth/google/link` | Send the Google popup's `credential` and `current_password` with the same session and link cookie. Request a new challenge for each attempt. |
| POST `/auth/google/unlink` | Confirm with `current_password`. Removal remains available when Google login is disabled. |

Keep the login and linking popups separate. A pending invitation for the
address must be resolved by an administrator before linking. Linking neither
accepts that invitation nor changes the user's role or department. One Google
subject can belong to only one account. The email shown is the snapshot saved
when the link was created.

Both successful changes revoke every existing session, including the current
one, and return a new session in the usual sign-in format. The proxy must
replace the session cookie immediately. A Google-only account cannot unlink
its only sign-in method. In production, a password must meet the current
sign-in policy to serve as a fallback. No Google password is requested.

## Google authentication backend (Phase 9.3)

The FastAPI backend reads `RAG_GOOGLE_CLIENT_ID` and `RAG_GOOGLE_SIGN_IN`
at startup.
Install the local requirements before enabling. Startup applies the PostgreSQL
schema for one-time challenges and allows a null password hash on Google-only
accounts. Existing passwords are unchanged. A missing password cannot be used
for password login or password changes.

| POST endpoint | Next.js integration contract |
| --- | --- |
| `/auth/google/challenge` | Returns the public Web client ID and a nonce for the Google popup. Sets a five-minute HttpOnly binding cookie. |
| `/auth/google/login` | Submit JSON with only `credential` (the Google ID token). Forward the binding cookie. On success, handle the session exactly like password login. |

The Next.js proxy must enforce same-origin requests on both endpoints. Relay the
binding cookie under the browser's proxy path and forward it only to the matching
Google endpoint. Preserve HttpOnly, SameSite Strict and production Secure flags.
Clear it after login. Never return the session token to browser JavaScript.
Request a fresh challenge after a failed attempt. A second challenge in the
same browser replaces the first cookie.

The verifier checks Google's signature, issuer, expiry, audience, nonce, verified
email and authorized presenter. Google public keys are cached according to HTTP
cache headers. The stable Google subject identifies returning users. Only an
active linked user or a current invitation can get a session. First-time
redemption requires Gmail or Google Workspace. Support for other mail providers
requires independent proof of mailbox ownership. The role and department are
copied from the invitation in the account creation transaction. This step
never automatically links an existing username to a Google account.

For tests set `TEST_CATALOG_DB=1` and run
`python -m unittest tests.test_google_login`. The suite generates a local signing
key, substitutes the public key response, and uses the Google verifier without
contacting Google. PostgreSQL changes roll back. It does not exercise the
browser popup, Google Console settings or live public key delivery.

## Google invitations (Phase 9.2)

The Google Web client ID is checked for format when enabled. The invitation
API runs in authenticated local mode after a backend restart and uses the
existing bearer session and `users.manage` permission. Creating an invitation
triggers delivery and grants no access until confirmation.

| Method and FastAPI route | Behavior |
| --- | --- |
| GET `/admin/invitations` | Filter by `status` (pending, accepted, expired or revoked). Use `limit` (1–100) and `offset` for pagination. |
| POST `/admin/invitations` | Supply `email`, `role_name`, `department_id` and optional `expires_in_hours` (1–720, default 48). |
| POST `/admin/invitations/{id}/revoke` | Revoke a pending invitation. |
| POST `/admin/invitations/{id}/reissue` | Send an empty JSON object or specify `expires_in_hours`. Replaces the latest unaccepted invitation with a new record retaining its role and department. |

Use the exact Google mailbox address. The API compares addresses case-insensitively
and preserves dots and aliases. To change the role or department, revoke the
pending entry and create a new one. The audit log records the action and resource
ID without the mailbox address. Password registration is independent. Set
`RAG_ALLOW_REGISTRATION=false` to disable open local password signup.

Run the isolated PostgreSQL tests with `TEST_CATALOG_DB=1` and
`python -m unittest discover -s tests -p test_invitations.py`. Each test rolls
back its schema and uses an injected test identity with real database permissions.

## Local injection classifier

Install the local requirements and run this once from the project root before starting the API.

```powershell
.\.venv-local\Scripts\python.exe -m app.guardrails.install_injection
```

The installer downloads the pinned [Protect AI DeBERTa v3 base v2](https://huggingface.co/protectai/deberta-v3-base-prompt-injection-v2) ONNX export and tokenizer into `storage/models/injection` and verifies their SHA-256 digests. The runtime loads them locally on the CPU. Missing or invalid model files prevent screened requests from proceeding. Restart the API after replacing files.

NeMo runs the local injection action after its deterministic input rules and before chat intent routing. Uploads are scanned after Presidio masking. Retrieved passages and cached evidence are screened locally. The score measures suspicion of prompt injection, not truth, topic, or every kind of unsafe content. Existing output and grounding checks remain separate. A user without personal uploads can still trigger Groq for topic classification.

Text is scanned in overlapping token windows. Clear high-risk results block a message or file. Ambiguous messages and uploads may send up to four flagged windows together to Groq. Only an explicit allowance passes. An excessive number of uncertain windows, a failed review or an unexpected verdict stops processing. Uncertain retrieved text is excluded locally without an external review call. This protects existing indexed passages at retrieval time without rewriting the collection. Review the Logfire span **Local injection classifier** for score, source, window count and decision.

## Local document security

Keep Microsoft Defender Antivirus enabled and updated. The local parser requires pywin32 on Windows. If Defender's command-line scanner is absent, install a working ClamAV scanner with updated signatures (`clamdscan` or `clamscan` on PATH). A failed, unavailable or timed-out scan stops ingestion. Scanner details stay out of user-facing errors. Audit events record the engine and file check result when available.

The upload API accepts up to 10 MiB per file. Local bulk imports and reprocessing support files up to 32 MiB. The service scans a temporary copy and parses the same bytes in a separate Python process. It checks file signatures, Office package structure, PDF attachments and actions, active HTML, and UTF-8 text. Declared MIME types are checked when specific. Plain text, CSV and Markdown have no unique binary signature.

The parser accepts up to 500 PDF pages or presentation slides, 2 million extracted characters and 2,048 Office archive entries with 64 MiB total expansion. A single entry over 1 MiB and 250 times its compressed size is rejected. Each API process allows two concurrent file checks. Antivirus has a 60-second timeout and parsing has 30 seconds and 512 MiB. Python network and process creation hooks provide extra protection. The worker runs under the API account and is not a separate security sandbox.

These checks apply to new local extractions. A binary duplicate can be skipped before parsing. Already indexed chunks are unchanged. The existing text guardrails run after file validation on user uploads. Passing file checks does not establish that the content is truthful or free of prompt injection.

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

Under public → Views, open `user_conversations` for chat counts and a JSON array of chat IDs, titles and timestamps, or `user_sessions` for active login counts and expiration times. Each view includes accounts with zero entries. The underlying tables keep separate conversations and logins. Streamlit creates a chat on first submission. Expired sessions are removed at startup and on login. If you have multiple sessions, expand your account name in the sidebar to sign out the others.

### Short-term and long-term memory

**Memories → Save memories automatically** defaults to on per account. English rules save introductions, roles and preferences. Reports of a successful fix, failed attempt or project decision can trigger one background Groq extraction after commit. The worker checks up to two prior turns in the same chat and validates quoted evidence against the transcript. General document answers no longer become episodes just because they are long. Use Save as experience for manual capture.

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

## Local document roles (RBAC phase 1)

PostgreSQL assigns one role per account through `users.role_name`. New accounts get
`member`. The first migration copies existing administrator status and retains
`admin_before_rbac` only on upgraded databases as historical data. Changing that
field has no effect. The API reports the current role and permissions in
`GET /conversations`. Streamlit displays the role beside the username.

| Role | Ask and read | Upload and stage revisions | Publish, restore, edit dates and priority | Share with everyone or selected users |
| --- | --- | --- | --- | --- |
| Viewer | Yes | No | No | No |
| Editor | Yes | Yes | No | No |
| Member | Yes | Yes | Yes | No |
| Manager | Yes | Yes | Yes | No |
| Admin | Yes | Yes | Yes | Yes |

An initial private upload becomes searchable immediately. Publishing applies to
revisions. Document changes remain owner-only. An administrator cannot edit
another account's files. Removing a publisher's sharing permission hides their
shares from recipients while that permission is absent. Restoring it restores
the existing audience. See Phase 5 for restrictions on historical answers.

Use this read-only PostgreSQL query to inspect effective permissions.

```sql
SELECT u.username, u.role_name, array_agg(p.permission ORDER BY p.permission) AS permissions
FROM users u LEFT JOIN user_permissions p ON p.user_id = u.id
GROUP BY u.id, u.username, u.role_name ORDER BY u.username;
```

The `roles`, `permissions` and `role_permissions` tables define grants. The
`user_permissions` view resolves them on each request. Administrators can inspect events under Administration > Audit log.

## Account administration (RBAC phase 2)

Sign in with an account that has `users.manage` and open **Administration**.
Search by username, filter by role, and select an account to inspect its
permissions. Choose a role or change **Account active**, review the preview,
confirm and select **Save changes**. Administrators cannot edit their own
access. Two simultaneous changes to the same account can trigger a conflict.
Refresh and review the latest account settings before retrying.

- Changing a role or disabling an account ends its sessions and outstanding
  browser tickets. A disabled user cannot sign in. Reactivation requires a
  new sign-in. Existing chats, memories and documents are retained.
- Disabling an account suspends its outgoing document shares. They become
  visible again when the owner is active and has sharing permission. Inactive
  users are excluded from the recipient picker. Saving a new recipient list
  replaces previous recipients, including any disabled accounts.
- Under **Active sessions**, use **Sign out** for one session or confirm
  **End all sessions** for a user with multiple sessions. Manage your own
  sessions from the sidebar. Session identifiers shown here are random IDs.
- Session revocation blocks future authenticated requests. It does not clear
  content already displayed in a browser or cancel work already running.

The local API exposes `GET /admin/users`, `PUT /admin/users/{target}` and
`GET` or `DELETE /admin/users/{target}/sessions`. Include the optional
`session_id` query parameter on DELETE to end a single session.

## Department access (RBAC phase 3)

In **Administration**, expand **Departments** to create a department. Select an
account and edit its department membership. Multiple memberships are supported.
Confirm and save. Membership edits end existing sessions. Sign back in to use
the new access. Users cannot edit their own membership.

In **Documents > My Documents**, select **Departments** for a new file or open
**Manage access** for a file you own. Administrators can select any department.
Managers can select their own departments. A user in any selected department can
read the document. Other existing visibility options still work. Published
history and future versions inherit document access. An administrator does
not automatically receive access to other users' department files.

PostgreSQL stores departments, memberships and file grants in `departments`,
`department_members` and `document_departments`. The `shareable_departments`
view checks the publisher's current access. If a manager leaves a department,
their outgoing shares to it stop working until the required access returns.
The `accessible_documents` function resolves the reader's current access before
version selection, dense and BM25 searches, and cache lookup. Removing access
does not erase answers already saved in chat history.

For a new local demo database, run `python -m app.create_department_demo` once
after the local API migration. It prints initial passwords for newly created
accounts and skips existing usernames. Use only for a local demo. Disable the
accounts after testing. The sample files in `examples/department-sharing` are
not automatically indexed.

Try uploading Engineering.txt as engineering_manager with Engineering selected.
Sign in as engineering_member and ask "What day is the Orchid architecture
review?" The file says Tuesday. Check that finance_member cannot see the file
in Shared Knowledge Base or retrieve it as a source. Use separate browser
profiles when testing multiple accounts at once.

## Temporary sharing and revision approval (RBAC phase 4)

In **Documents > My Documents**, use **Manage access** or the upload form.
Choose Everyone, Selected users or Departments. Set optional start and end
times in IST (UTC+05:30). Blank fields mean immediate access and no expiry.
The same window applies to the entire selected audience. PostgreSQL stores
timezone-aware timestamps in document_catalog.access_from and access_until.
The start is inclusive and the end exclusive. The owner retains access.

Document effective dates still control which revision applies. The sharing
window controls whether the reader can search any revision, including past
ones. Eligibility is recalculated on the next request, before cache lookup
and search. Ending access does not cancel an in-flight request or erase
previous chat messages. Refresh an open Documents page to update its list.

First uploads keep existing behavior. Editors need a reviewer for revisions.
Owners with publishing permission may publish their own revisions directly
or request a review. The reviewer gets access to the submitted draft only.
Approval keeps the document's existing audience and effective dates.

1. Sign in as hr_member and upload examples/approval/Juniper_v1.txt, then
   Juniper_v2.txt separately. Select the existing document if prompted.
2. Open the staged version, select Submit for approval, choose hr_manager
   and send the request. Members can try this without changing roles.
3. Sign in as hr_manager. Under Documents > Approvals inspect the text,
   confirm review, and approve or reject. Rejection requires a note.
4. As the author, ask "What day is the Juniper orientation workshop?"
   The initial version says Tuesday. After approval it says Thursday.

Managers must still share a department with the author. An administrator
may review across departments. A reviewer cannot approve their own draft.
Pending requests block direct publication and edits to priority or dates.
The owner can withdraw and reassign if necessary. Rejected drafts cannot
be published. Upload corrected content to create a new revision.
If the active version changes, withdraw and resubmit against the new base.
PostgreSQL stores decisions and notes in document_reviews. Approval reuses
the existing publication checks and index verification. A failure rolls
back the decision and keeps the previous version active.

## Audit log and protected memory (RBAC phase 5)

Open **Administration > Audit log**. Filter by actor, action, outcome and
inclusive calendar dates in IST. Select an event for details. The API
requires audit.read and uses a descending event ID cursor.

The application stores metadata in audit_events. Allowed means the API
operation succeeded. Denied includes unauthorized and hidden resources.
Error covers invalid requests and execution failures. A filtered history
read is allowed with hidden_answers in the details. A chat.query event may
include source version IDs and the RAG trace ID. Audit starts with deployment
and uses best-effort writes after requests. Monitor Logfire for "Audit
persistence failed". The table has no automatic retention policy.

Document-backed transcript responses are rechecked on every read. The app
keeps user questions, but hides answers and their entire metadata when
their evidence access cannot be confirmed. A conservative scope includes
the documents eligible for the turn because follow-ups can use memory.
An unrelated revocation can therefore hide a response too. Old answers
without document IDs require an identical evidence fingerprint. Changes
also exclude stale episodes from listings, saving and recall. Redis entries
become ineligible when the scope changes and physically expire on their TTL.
These checks are for the versioned local profile. They do not erase PostgreSQL
history, checkpoints, previously displayed text, or user-entered information.

See [the RBAC interview guide](docs/RBAC-interview-guide.html).
