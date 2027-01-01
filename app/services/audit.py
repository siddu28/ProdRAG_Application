"""Metadata-only audit events for the local API, including streaming responses."""
from contextvars import ContextVar
from uuid import UUID

import anyio
import logfire
from fastapi import APIRouter, Depends, HTTPException, Query
from opentelemetry import trace
from psycopg.types.json import Jsonb
from pydantic import AwareDatetime

from app.services import database

_event = ContextVar("audit_event", default=None)

# Match registered route templates, never raw paths, free text, headers or request bodies.
ACTIONS = {
    "POST /auth/login": "account.login", "POST /auth/register": "account.register",
    "POST /auth/google/login": "account.google_login",
    "POST /auth/google/review": "invitation.verify",
    "POST /auth/google/accept": "invitation.accept",
    "GET /auth/identities": "account.identities",
    "POST /auth/google/link/challenge": "account.google_link_start",
    "POST /auth/google/link": "account.google_link",
    "POST /auth/google/unlink": "account.google_unlink",
    "POST /auth/password": "account.password_change",
    "POST /auth/logout": "account.logout", "POST /auth/logout-others": "session.end_others",
    "POST /auth/browser": "session.resume",
    "GET /admin/audit": "audit.read",
    "GET /admin/health": "health.read",
    "GET /admin/users": "users.list", "PUT /admin/users/{target}": "account.update",
    "POST /admin/departments": "department.create",
    "GET /admin/invitations": "invitation.list",
    "POST /admin/invitations": "invitation.create",
    "POST /admin/invitations/{target}/revoke": "invitation.revoke",
    "POST /admin/invitations/{target}/reissue": "invitation.reissue",
    "GET /admin/users/{target}/sessions": "session.list",
    "DELETE /admin/users/{target}/sessions": "session.revoke",
    "GET /documents/recipients": "sharing.recipients", "GET /documents/departments": "sharing.departments",
    "GET /documents/versions": "document.list", "POST /documents": "document.upload",
    "POST /documents/versions/compare": "version.compare",
    "PUT /documents/{document}/sharing": "document.share",
    "PUT /documents/versions/{version}/validity": "version.validity",
    "PUT /documents/versions/{version}/authority": "version.priority",
    "POST /documents/versions/{version}/publish": "version.publish",
    "GET /reviews": "review.list", "POST /reviews/submit/{version}": "review.submit",
    "GET /reviews/{review}/preview": "review.preview",
    "POST /reviews/{review}/decision": "review.decision",
    "POST /query": "chat.query", "POST /query/stream": "chat.query",
    "GET /conversations/{thread}": "history.read", "DELETE /conversations/{thread}": "history.delete",
    "GET /memories": "memory.read", "POST /memories/episodes/{message_id}": "memory.save_episode",
    "POST /memories": "memory.create", "PUT /memories/{item}": "memory.edit",
    "DELETE /memories/{item}": "memory.delete", "PUT /memories/automatic": "memory.settings",
}


def annotate(**fields):
    event = _event.get()
    if event is not None:
        event.update(fields)


def record(action, code, metadata):
    actor = metadata.pop("actor", None)
    resource = metadata.pop("resource", None)
    if code in (401, 403, 404, 429) or metadata.pop("blocked", False):
        outcome = "denied"
    elif code >= 400 or metadata.pop("failed", False):
        outcome = "error"
    else:
        outcome = "allowed"
    if action == "review.decision" and metadata.get("decision"):
        action = "review." + metadata["decision"]
    ctx = trace.get_current_span().get_span_context()
    trace_id = metadata.pop("trace_id", None) or (trace.format_trace_id(ctx.trace_id) if ctx.is_valid else None)
    with logfire.span("Authorization decision", action=action, outcome=outcome,
                      actor_id=str(actor or "anonymous"), resource_id=str(resource or ""),
                      http_status=code, **metadata):
        with database.pool.connection() as db:
            db.execute("""INSERT INTO audit_events(actor_id,action,resource_id,outcome,http_status,details,trace_id)
                       VALUES (%s,%s,%s,%s,%s,%s,%s)""",
                       (actor, action, resource, outcome, code, Jsonb(metadata), trace_id))


class AuditMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        metadata = {}
        token = _event.set(metadata)
        code = 500

        async def observe(message):
            nonlocal code
            if message["type"] == "http.response.start":
                code = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, observe)
        except BaseException:
            code = 500
            raise
        finally:
            _event.reset(token)
            route = getattr(scope.get("route"), "path", "")
            action = ACTIONS.get(scope["method"] + " " + route)
            if not action and route and code in (401, 403, 404):
                action = "access.denied"
            if action:
                for value in scope.get("path_params", {}).values():
                    try:
                        metadata.setdefault("resource", UUID(str(value)))
                    except ValueError:
                        pass
                try:
                    with anyio.CancelScope(shield=True):
                        await anyio.to_thread.run_sync(record, action, code, metadata)
                except Exception as exc:
                    logfire.error("Audit persistence failed", kind=type(exc).__name__)


def routes(current_user):
    router = APIRouter()

    @router.get("/admin/audit")
    def events(user=Depends(current_user), actor: UUID | None = None, action: str | None = None,
               outcome: str | None = None, since: AwareDatetime | None = None,
               until: AwareDatetime | None = None, before: int | None = None,
               limit: int = Query(50, ge=1, le=200)):
        with database.pool.connection() as db:
            database.require_permission(db, user, "audit.read")
            if since and until and since >= until:
                raise HTTPException(422, "Choose a valid date range.")
            filters, values = [], []
            for clause, value in (("e.actor_id=", actor), ("e.action=", action), ("e.outcome=", outcome),
                                  ("e.created_at>=", since), ("e.created_at<", until), ("e.id<", before)):
                if value is not None:
                    filters.append(clause + "%s")
                    values.append(value)
            where = " AND ".join(filters) or "true"
            rows = db.execute("""SELECT e.*,u.username FROM audit_events e
                LEFT JOIN users u ON e.actor_id=u.id WHERE """ + where +
                " ORDER BY e.id DESC LIMIT %s", (*values, limit + 1)).fetchall()
            return {"events": rows[:limit], "more": len(rows) > limit,
                    "actions": [r["action"] for r in db.execute("SELECT DISTINCT action FROM audit_events ORDER BY action")],
                    "actors": db.execute("SELECT id,username FROM users ORDER BY username").fetchall()}

    return router
