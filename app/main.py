import asyncio
import hashlib
from pathlib import Path
from time import perf_counter
from uuid import UUID
import anyio
import logfire
import os
import json
from app.config import settings
from app.tracing import configure, usage

configure("enterprise-rag")

from fastapi import FastAPI, Response
from fastapi.responses import StreamingResponse
from app.agents.graph import rag_agent
if settings.LOCAL_RAG:
    from app.guardrails.local import guard
    from app.ingestion.uploads import router, workspace_key, revisions
    from app.services import answer_cache
else:
    from app.guardrails.rails import initialize_rails, guard

from pydantic import BaseModel
from typing import Optional


app = FastAPI(title="Enterprise Agentic RAG API")


def conversation_id(session, thread):
    if not session:
        return thread
    return hashlib.sha256(f"{session}/{thread}".encode()).hexdigest()


if settings.LOCAL_RAG:
    app.include_router(router)

    @app.delete("/conversations/{session}/{thread}")
    def delete_conversation(session: UUID, thread: UUID):
        key = conversation_id(session, thread)
        rag_agent.checkpointer.delete_thread(key)
        answer_cache.invalidate(workspace_key(session), key)
        return {"deleted": True}


@app.on_event("startup")
def startup_event():
    if not settings.LOCAL_RAG:
        initialize_rails()


class QueryRequest(BaseModel):
    q: str
    session: UUID | None = None
    thread_id: Optional[str] = "default_user"


@app.get("/")
def home():
    return {"message": "Enterprise LangGraph RAG API is live."}


@app.get("/graph")
def get_graph_image():
    try:
        png_bytes = rag_agent.get_graph().draw_mermaid_png()
        return Response(content=png_bytes, media_type="image/png")
    except Exception as e:
        return {"error": f"Could not generate graph image: {e}"}


@app.post("/query")
def query(request: QueryRequest):
    return execute(request, lambda event: None)


@app.post("/query/stream")
async def stream_query(request: QueryRequest):
    # Keep a complete query on one worker so spans share the same trace context.
    async def lines():
        queue = asyncio.Queue()
        loop = asyncio.get_running_loop()

        def send(event):
            loop.call_soon_threadsafe(queue.put_nowait, event)

        def worker():
            try:
                send({"result": execute(request, send)})
            finally:
                send(None)

        async with anyio.create_task_group() as group:
            group.start_soon(anyio.to_thread.run_sync, worker)
            while (event := await queue.get()) is not None:
                yield json.dumps(event) + "\n"

    return StreamingResponse(lines(), media_type="application/x-ndjson",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


def execute(request, send):
    started = perf_counter()
    steps = []
    stats = {"calls": 0, "tokens": 0}
    token = usage.set(stats)
    try:
        with logfire.span("Answer question", model=settings.LOCAL_GROQ_MODEL if settings.LOCAL_RAG else "gateway"):
            events = run_query(request)
            while True:
                try:
                    event = next(events)
                except StopIteration as done:
                    result = done.value
                    break
                steps.append(event["progress"])
                send(event)
            result.update(steps=steps, seconds=round(perf_counter() - started, 2), **stats)
            logfire.info("Answer complete", status=result["status"], chunks=len(result["sources"]),
                         seconds=result["seconds"], model_calls=stats["calls"], total_tokens=stats["tokens"])
            return result
    finally:
        usage.reset(token)


def run_query(request: QueryRequest):
    q = request.q
    thread_id = conversation_id(request.session, request.thread_id)
    workspace = workspace_key(request.session) if settings.LOCAL_RAG else ""
    revision = revisions.get(workspace, "") if settings.LOCAL_RAG else ""
    if workspace and not revision and (Path("storage/processed/uploads") / workspace).is_dir():
        revision = "existing"
    scope = (workspace, thread_id, revision)
    vector = None

    initial_state = {
        "messages": [{"role": "user", "content": q}],
        "current_query": q,
        "workspace": workspace,
        "documents": [],
        "plan": ["Start"],
        "status": "Initializing Graph...",
    }
    config = {"configurable": {"thread_id": thread_id}}

    try:
        # Gate 1: NeMo Guardrails — blocks off-topic / jailbreaks
        yield {"progress": "Checking your question"}
        with logfire.span("Check guardrails"):
            rail_fired, rail_response = guard(q, bool(revision)) if settings.LOCAL_RAG else guard(q)
        if rail_fired:
            logfire.info(f"Request blocked by guardrails | thread={thread_id}")
            return {
                "question": q,
                "answer": rail_response,
                "thought_process": ["Intent: Guardrails Fired", "Retrieval: Skipped"],
                "status": "Blocked by guardrails.",
                "sources": [],
            }

        if settings.CACHE_ENABLED and request.thread_id not in (None, "default_user") and answer_cache.eligible(q):
            yield {"progress": "Checking the semantic cache"}
            try:
                cached, kind, vector = answer_cache.lookup(scope, q)
            except Exception:
                logfire.warning("Semantic cache unavailable")
                cached, kind = None, "unavailable"
            logfire.info("Cache decision", outcome=kind)
            if cached:
                yield {"progress": f"Reusing an {kind} match" if kind == "exact" else "Reusing a semantic match"}
                initial_state.update(documents=cached.sources, final_answer=cached.answer,
                                     plan=["Cache hit"], status="Served from cache.")
                initial_state["messages"].append({"role": "assistant", "content": cached.answer})
                rag_agent.update_state(config, initial_state, as_node="responder")
                return {"question": q, "answer": cached.answer, "cache": kind,
                        "thought_process": ["Cache hit"], "status": "Served from cache.",
                        "sources": cached.sources}

        # Gate 2: Semantic Cache — serve instantly if a similar query was answered before
        if not settings.LOCAL_RAG and os.getenv("USE_SEMANTIC_CACHE", "false").lower() == "true":
            try:
                from app.services.gcp.redis_semantic_cache import check_cache
                cached = check_cache(q)
                if cached:
                    logfire.info(f"Semantic cache HIT | thread={thread_id}")
                    return {
                        "question": q,
                        "answer": cached,
                        "thought_process": ["Semantic Cache HIT — instant response"],
                        "status": "Served from cache.",
                        "sources": [],
                    }
            except Exception as e:
                logfire.warning(f"Cache check failed (non-fatal): {e}")

        # Gate 3: LangGraph RAG pipeline
        yield {"progress": "Planning the response"}
        final_output = {}
        for mode, value in rag_agent.stream(
            initial_state, config=config, stream_mode=["custom", "values"]
        ):
            if mode == "custom":
                yield {"progress": value}
            else:
                final_output = value

        answer = final_output.get("final_answer", "")

        if vector is not None and answer and final_output.get("documents"):
            answer_cache.save(scope, q, vector, answer, final_output["documents"])

        # Store successful answer in semantic cache for future hits
        if not settings.LOCAL_RAG and os.getenv("USE_SEMANTIC_CACHE", "false").lower() == "true" and answer:
            try:
                from app.services.gcp.redis_semantic_cache import set_cache
                set_cache(q, answer)
            except Exception:
                pass

        return {
            "question": q,
            "answer": answer,
            "thought_process": final_output.get("plan"),
            "status": final_output.get("status"),
            "sources": final_output.get("documents", []),
        }

    except Exception as e:
        logfire.exception("Backend execution failed")
        return {
            "question": q,
            "answer": "I apologize, but I encountered an internal error. Please try again.",
            "thought_process": ["Error encountered during execution."],
            "status": "error",
            "sources": [],
        }
