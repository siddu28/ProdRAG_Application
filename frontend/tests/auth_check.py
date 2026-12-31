"""Run from repository root with the local API environment and a built frontend."""
import os
import subprocess
import sys
import time
from contextlib import nullcontext
from pathlib import Path
from threading import Thread
from types import SimpleNamespace
from urllib.request import urlopen

import psycopg
import uvicorn
from fastapi import FastAPI

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.environ["LOCAL_RAG"] = "true"
from app.accounts import database, router

app = FastAPI()
for route in router.routes:
    if route.path in {"/auth/login", "/auth/register", "/auth/logout", "/auth/logout-others", "/conversations"}:
        if "GET" in route.methods or route.path.startswith("/auth/"):
            app.router.routes.append(route)


@app.get("/")
def health():
    return {"ok": True}


with psycopg.connect(**database.pool.kwargs) as db, db.transaction(force_rollback=True):
    # Empty session-local copies prevent test requests reading or writing live accounts.
    for name in ("users", "sessions", "department_members", "departments", "user_permissions",
                 "documents", "conversations"):
        db.execute(f"CREATE TEMP TABLE {name} (LIKE public.{name} INCLUDING DEFAULTS)")
    database.pool = SimpleNamespace(connection=lambda: nullcontext(db))
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=8108, log_level="error"))
    thread = Thread(target=server.run, daemon=True)
    thread.start()
    env = dict(os.environ, ATLAS_BACKEND_URL="http://127.0.0.1:8108",
               TEST_URL="http://127.0.0.1:3001", ISOLATED_AUTH="1", NEXT_TELEMETRY_DISABLED="1")
    os.chdir(ROOT / "frontend")
    node = subprocess.Popen(["node", "node_modules/next/dist/bin/next", "start", "-H",
                             "127.0.0.1", "-p", "3001"], env=env)
    try:
        for _ in range(60):
            if not thread.is_alive() or node.poll() is not None:
                raise RuntimeError("Isolated test servers failed to start")
            try:
                with urlopen(env["TEST_URL"] + "/api/atlas/health", timeout=1):
                    break
            except OSError:
                time.sleep(.25)
        else:
            raise RuntimeError("Test servers timed out")
        subprocess.run(["node", "node_modules/@playwright/test/cli.js", "test"], env=env, check=True)
    finally:
        node.terminate()
        node.wait(timeout=10)
        server.should_exit = True
        thread.join(timeout=5)
