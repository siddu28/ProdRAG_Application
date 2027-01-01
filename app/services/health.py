"""Loopback dependency probes. Health requests never send a prompt to Groq."""
from concurrent.futures import ThreadPoolExecutor, wait
from threading import Lock
from time import monotonic

import httpx
import logfire
from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from app.config import settings
from app import runtime
from app.services import database, limits

_lock = Lock()
_executor = ThreadPoolExecutor(max_workers=6, thread_name_prefix="health")
_snapshot = None
_expires = 0
_pending = {}
_headers = {"Cache-Control": "no-store"}


def postgres():
    with database.pool.connection(timeout=1) as db, db.transaction():
        db.execute("SET LOCAL statement_timeout = '1500ms'")
        db.execute("SELECT id FROM users LIMIT 0")
    return True


def qdrant():
    url = settings.QDRANT_URL + "/collections/" + settings.QDRANT_COLLECTION
    response = httpx.get(url, timeout=1.5, trust_env=False)
    info = response.raise_for_status().json()["result"]
    return info["status"] in ("green", "yellow")


def presidio():
    return httpx.get(runtime.PRESIDIO_URL + "/health", timeout=1.5,
                     trust_env=False).raise_for_status().json()["ready"] is True


def probes():
    from app.gateway import get_langchain_llm
    checks = {"PostgreSQL": postgres, "Qdrant": qdrant, "Presidio": presidio,
              "Redis limits": lambda: limits.client().eval("return 1", 0) == 1,
              "Groq cooldown": lambda: get_langchain_llm().available()}
    if settings.CACHE_ENABLED:
        from app.services.answer_cache import INDEX
        checks["Answer index"] = lambda: bool(limits.client().execute_command("FT.INFO", INDEX))
    return checks


def _check(test):
    start = monotonic()
    try:
        ok = bool(test())
    except Exception:
        ok = False
    return {"ok": ok, "ms": round((monotonic()-start)*1000)}


def snapshot():
    # One refresh per process. A stuck probe can't create an unbounded queue.
    global _expires, _snapshot
    with _lock:
        if _snapshot is not None and monotonic() < _expires:
            return _snapshot
        checks = probes()
        for name, test in checks.items():
            if name not in _pending or _pending[name].done():
                _pending[name] = _executor.submit(_check, test)
        done, _ = wait(list(_pending.values()), timeout=2.5)
        results = {name: job.result() if job in done else {"ok": False, "ms": None}
                   for name, job in _pending.items() if name in checks}
        failed = sorted(name for name, result in results.items() if not result["ok"])
        required = set(failed) - {"Answer index", "Groq cooldown"}
        state = "unavailable" if required else "degraded" if failed else "ready"
        if _snapshot is None or _snapshot["failed"] != failed:
            logfire.info("Dependency health changed", state=state, failed=failed)
        _snapshot = dict(status=state, checks=results, failed=failed)
        _expires = monotonic() + 5
        return _snapshot


def routes(current_user):
    router = APIRouter()

    @router.get("/health/live")
    async def live():
        return JSONResponse({"status": "live"}, headers=_headers)

    @router.get("/health/ready")
    def ready():
        state = snapshot()["status"]
        return JSONResponse(dict(status=state, registration=runtime.REGISTRATION_OPEN,
                                 google_enabled=bool(runtime.GOOGLE_CLIENT_ID),
                                 production=runtime.PRODUCTION),
                            status_code=503 if state == "unavailable" else 200, headers=_headers)

    @router.get("/admin/health")
    def details(user=Depends(current_user)):
        with database.pool.connection() as db:
            database.require_permission(db, user, "audit.read")
        return JSONResponse(snapshot(), headers=_headers)

    return router
