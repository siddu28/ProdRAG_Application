"""Read-only checks for the loopback Atlas stack. No Groq requests."""
import os
from pathlib import Path
import sys

import httpx
import psycopg
import redis

root = Path(__file__).resolve().parents[2]
os.chdir(root)
sys.path.insert(0, str(root))
os.environ["LOCAL_RAG"] = "true"
from app.config import settings
from app.services.database import pool

failed = []


def check(label, test):
    try:
        ok = bool(test())
    except Exception as exc:
        # Never emit URLs, server responses or connection strings.
        ok = False
        label += " (" + type(exc).__name__ + ")"
    if not ok:
        failed.append(label)
    print("PASS" if ok else "FAIL", label)


def database():
    with psycopg.connect(**pool.kwargs, connect_timeout=4) as db:
        return db.execute("""SELECT bool_and(to_regclass(name) IS NOT NULL) AS ready
            FROM unnest(ARRAY['users','conversations','messages','document_catalog',
                 'document_versions','audit_events','user_memories']) AS tables(name)""").fetchone()["ready"]


def cache():
    client = redis.Redis(host="127.0.0.1", password=os.environ["RAG_REDIS_PASSWORD"],
                         socket_connect_timeout=3, socket_timeout=3)
    return client.ping() and client.execute_command("FT.INFO", "rag_answers_v1")


if __name__ == "__main__":
    with httpx.Client(base_url="http://127.0.0.1:3000", timeout=10, trust_env=False) as web:
        check("Production build exists", lambda: Path("frontend/.next/BUILD_ID").is_file())
        check("Atlas reaches API", lambda: web.get("/api/atlas/health").json().get("online") is True)
        check("Anonymous account access refused", lambda: web.get("/api/atlas/account").status_code == 401)
        check("Private responses bypass caching",
              lambda: "no-store" in web.get("/api/atlas/account").headers.get("cache-control", ""))
        check("PostgreSQL core tables", database)
        check("Redis answer index", cache)
        check("Presidio scanner", lambda: web.post("http://127.0.0.1:5305/protect",
              json={"texts": ["Atlas ready"]}).json() == ["Atlas ready"])
        for name in dict.fromkeys([settings.DENSE_COLLECTION, settings.QDRANT_COLLECTION, "rag_memory_episodes"]):
            check("Qdrant " + name, lambda: web.get(
                "http://127.0.0.1:6333/collections/" + name).json()["result"]["status"] == "green")
    sys.exit(int(bool(failed)))
