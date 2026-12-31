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
