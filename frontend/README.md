# Atlas · Enterprise RAG

Atlas is a separate Next.js and TypeScript frontend. It uses the existing local FastAPI server and PostgreSQL accounts. Streamlit can run independently.

## Run locally

Start the existing backend on port 8000. From the repository root, using Node.js 24 and npm, run the following in PowerShell.

```powershell
Set-Location frontend
npm.cmd ci
npm.cmd run build
npm.cmd start
```

Open [Atlas](http://127.0.0.1:3000). For development use `npm.cmd run dev` in place of the build and start commands. Only one server can bind port 3000. The optional server-side environment variable `ATLAS_BACKEND_URL` defaults to `http://127.0.0.1:8000`.

## What to try

- Sign in with an existing account or register a new one. Registration creates a real account on the shared backend.
- Open a recent conversation or filter a list. Refresh to keep the selected section. Switch the color theme and try the mobile menu.
- Check My account for departments, role and session count. FastAPI controls permissions and data access. Navigation reflects the returned permissions.
- Choose **New chat** or reopen a conversation. The first send creates a thread. Follow-ups reuse its ID. FastAPI streams progress over NDJSON and returns a complete answer after its checks finish. Expand steps and retrieved chunks below each answer. Deleting a conversation removes it from the shared backend for both interfaces.
- In **Documents**, upload one PDF, DOCX, PPTX, HTML, TXT, Markdown or CSV at a time (up to 10 MB). Uploads default to private. Authorized users can select an audience before processing. **Index separately** keeps that selection. **Manage access** updates an existing document. Sharing windows use local time, while document validity dates use UTC with an exclusive end date.
- Duplicate detection and revision matching use the owner and exact audience. Choose the same departments or selected users as the original when uploading a revision. Finance alone and Finance plus DevOps are different audiences. For an independent document, use a distinct filename. **Manage access** changes the audience for the whole history.
- Within that audience, exact and normalized duplicates are skipped. If FastAPI returns possible matches, inspect the passages and choose a revision target or index separately. A recognized revision can go straight to staging. Use **Compare versions** to inspect changes before publication. If the audience changes after staging, restore the original audience before publishing or approving the revision.
- Depending on permissions, publish or restore versions, set source priority, request approval or withdraw a pending request. Assigned reviewers can preview the staged text under **Approvals** and compare against an accessible base version. Approval publishes the revision. These actions update the same data used by both frontends.
- Open **Memory** to search, add, edit or remove personal details and preferences. Switching automatic memory off leaves existing entries available. Use **Save as experience** under a supported document answer. Experiences can be inspected or deleted. The backend checks source freshness before saving and filters the list against current access. A source link appears when the conversation is still available.
- **Administration** requires `users.manage`. Use the Users tab to search and filter accounts. Select the session count to view expiry times and revoke individual or all sessions for another user. Edit access to change roles, memberships and account status. Confirming a change signs that account out across both frontends. Self-edits are disabled. Use My account for your own sessions.
- Create a department with **New department**, then assign it through **Edit access**. Select a department to view its members. **Permissions** displays the current role grants from FastAPI.
- **Audit log** requires `audit.read`. Filter by actor, action, outcome and local date range. Use Older and Newer to page through events. Expand a row to inspect request status, resource IDs, metadata and available trace IDs.
- **Evaluation** displays the saved offline studies. Change metrics and retrieval settings, inspect the sample counts and export the active comparison as CSV. Percentage metrics export as fractions. All data comes from the project evaluation corpus. Uploading a document does not change these results.
- [Streamlit](http://127.0.0.1:8501) remains available independently. It may require a separate sign-in.

## Refresh the evaluation snapshot

From the repository root, run `.venv-local\Scripts\python.exe frontend/scripts/evaluation.py` after updating the saved reports under `evals/`. Rebuild Atlas to include the refreshed snapshot. The script extracts aggregate scores, sample sizes and the two changed recall cases without sending prompts or source text to the browser. No API keys or model calls are needed.

The Next.js API routes exchange credentials for an HttpOnly, SameSite Strict cookie scoped to /api/atlas with a 24-hour lifetime. Ordinary sign-out closes the current Atlas session. Confirming **Sign out other sessions** also revokes other sessions for that account, including Streamlit. Only the theme preference is saved in local storage. Local HTTP is for loopback development. With HTTPS set ATLAS_HTTPS=true and preserve the original Host header.

## Verification

Run `npm.cmd run typecheck` and `npm.cmd test` from this directory with Chrome installed and the app running. The member navigation test uses fixture data. The real authentication test is skipped by default.

For the full suite, build first and run the following from the **repository root** with local PostgreSQL running and ports 8108 and 3001 free.

```powershell
.venv-local\Scripts\python.exe frontend/tests/auth_check.py
```

The helper uses the existing FastAPI account and thread creation handlers, a controlled streamed answer and the real PostgreSQL message writer with temporary tables. It tests the frontend independently of Groq and Qdrant. It rolls back the transaction and shuts down the test servers. Screenshots are written to frontend/test-results.

Document tests exercise the multipart proxy with a fixture FastAPI upload and version service. Browser fixtures cover permission-dependent controls, sharing and reviewer decisions. They do not modify the live document library or verify indexing quality.

Memory tests use temporary rows and fixture handlers to verify the browser and proxy, including answer ID lookup. They do not write to the live Qdrant collection or exercise model-based memory extraction.

Administration tests run the FastAPI account-management and audit handlers against temporary PostgreSQL tables and seeded audit events. The suite checks viewer restrictions, session revocation, account changes, department assignment and audit filtering.

## Phase 7 live acceptance

Use Atlas as the primary demo UI. Keep Streamlit available independently on loopback port 8501. The two clients share the API and storage, so switching clients cannot undo a backend change.

With the local live test files present, run this from the repository root in a development environment with Chrome installed. This consumes Groq quota and creates audit events and traces.

```powershell
.venv-local\Scripts\python.exe frontend/tests/live_check.py --local-live
```

The browser signs in as a temporary manager, a teammate and a member of another department. A synthetic Kubernetes policy specifies 37 days of retention. The test checks duplicate handling, retrieval, citations after refresh, exact reuse, a case-only semantic cache hit, previous-question recall, saved experience and department isolation. A staged change to 53 days should become visible only after publication. The final checks cover contact information, profile recall in a new chat and logout.

The runner removes the generated accounts, departments, checkpoints, scoped cache entries, upload artifacts and vectors during normal teardown. Audit events and telemetry remain. A killed process can leave fixtures behind. The runner prints the unique fixture prefix for investigation. Never run it against production.

## Phase 8 readiness baseline

Run the following read-only local preflight from the repository root. It returns a nonzero exit code if a check fails and makes no Groq calls.

```powershell
.venv-local\Scripts\python.exe frontend/scripts/local_readiness.py
```

It checks for a build artifact, API reachability through Atlas, anonymous access rejection, cache headers, PostgreSQL tables, Redis search index, Presidio response and Qdrant collection health. It assumes a populated local stack. A new installation may still need its first episode. A green result covers local dependencies only.

Before public deployment, replace demo credentials, review registration and secrets, configure HTTPS and secure cookies, and enforce request limits on authentication, uploads and queries. Measure concurrent streaming, cold model startup, memory use and provider fallback behavior. Exercise backup restoration across PostgreSQL, uploaded files and Qdrant, verify monitoring, then rehearse rollback in staging.

### Phase 8.2 · Accounts and server secrets

**Local use.** Existing passwords continue to work. New passwords require 15 characters after trimming outer whitespace. In **My account → Change password**, enter the current password and confirm a different new password. A successful update replaces the Argon2 hash and revokes every existing session and linked browser ticket in one PostgreSQL transaction. Atlas receives a fresh session. If the network drops after the change, sign in with the new password. The audit action is `account.password_change`. Set `RAG_ALLOW_REGISTRATION=false` on FastAPI to close local sign-up.

**Before enabling production**, provision a separate database with an authorized administrator and a private passphrase. If migrating existing accounts, change short passwords through Atlas first. Production rejects short passwords at sign-in and disables self-registration. Replace demo credentials and rotate previously shared API keys with the providers. Keep the backend, databases and backup UI private.

| Process | Required production configuration |
|---|---|
| Both | Set `RAG_ENV=production` in the process environment before startup. The Next.js build alone does not activate this mode. |
| FastAPI | Set `LOCAL_RAG=true` to use the authenticated stack. Set `LOCAL_RETRIEVAL_PROFILE=bge256_v1`, `RETRIEVAL_MODE=hybrid` and `RERANK_MODE=off` to match the current indexes. |
| FastAPI secrets | Supply `GROQ_API_KEY`, `RAG_PG_PASSWORD`, `RAG_REDIS_PASSWORD` and optionally `LOGFIRE_TOKEN`. For each value use an environment variable or its `_FILE` counterpart pointing at a mounted single-line secret. Supply only one source per secret. Restart after rotation. |
| Atlas | Set `ATLAS_ORIGIN=https://atlas.example.com` using the actual public hostname without a trailing slash. Terminate TLS at the reverse proxy and preserve the original Host header. The default API address is loopback. Keep provider and database secrets out of the frontend process. |

Production skips the app's local dotenv loaders, requires secure Atlas cookies, and separates session hashes from local ones. The local browser-ticket flow is disabled in production. The loopback preflight assumes local mode. Verify the real HTTPS endpoint separately before deployment.

### Phase 8.3 · Rate limiting and abuse prevention

Redis is required for authentication attempts, chat, upload processing and model requests, even when semantic answer caching is disabled. The isolated browser suite also needs Redis. See the [interview and operations guide](../docs/Phase-8.3-interview-guide.md) for rolling windows, active slots, configuration, audit events, failure handling, worked examples and tests.

### Phase 8.4 · Capacity and startup

See the [capacity report](../docs/Phase-8.4-capacity.md) for the reproducible FastAPI benchmark, startup costs, thread settings, local memory pressure and staging recommendations.

### Phase 8.5 · Monitoring and recovery

Open **My account → Service health** with the `audit.read` permission. The [recovery guide](../docs/Phase-8.5-recovery.md) covers the health endpoints, safe retry boundaries, interrupted chats and operational checks.
