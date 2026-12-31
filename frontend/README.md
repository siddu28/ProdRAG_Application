# Atlas · Enterprise RAG

Phase 1 is a separate Next.js and TypeScript frontend. It uses the existing local FastAPI server and PostgreSQL accounts. Streamlit can run independently.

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
- Use [Streamlit](http://127.0.0.1:8501) for sending new messages, uploads, edits, evaluation and administrative actions. It may require a separate sign-in.

The Next.js API routes exchange credentials for an HttpOnly, SameSite Strict cookie scoped to /api/atlas with a 24-hour lifetime. Ordinary sign-out closes the current Atlas session. Confirming **Sign out other sessions** also revokes other sessions for that account, including Streamlit. Only the theme preference is saved in local storage. Local HTTP is for loopback development. With HTTPS set ATLAS_HTTPS=true and preserve the original Host header.

## Verification

Run `npm.cmd run typecheck` and `npm.cmd test` from this directory with Chrome installed and the app running. The member navigation test uses fixture data. The real authentication test is skipped by default.

For all three tests, build first and run the following from the **repository root** with local PostgreSQL running and ports 8108 and 3001 free.

```powershell
.venv-local\Scripts\python.exe frontend/tests/auth_check.py
```

The helper runs the existing FastAPI account handlers against empty temporary PostgreSQL tables, rolls back the transaction and shuts down the test servers. Screenshots are written to frontend/test-results.
