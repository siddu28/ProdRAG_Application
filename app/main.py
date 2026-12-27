# ============================================================
# CRITICAL: logfire MUST be configured before ALL other imports
# so that spans from all modules are captured from the start.
# ============================================================
import logfire
import os
import json
from dotenv import load_dotenv

load_dotenv()
from app.config import settings
logfire.configure(send_to_logfire=False) if settings.LOCAL_RAG else logfire.configure(token=os.getenv("LOGFIRE_TOKEN"))

# Now safe to import app modules
from fastapi import FastAPI, Response
from fastapi.responses import StreamingResponse
from app.agents.graph import rag_agent
if settings.LOCAL_RAG:
    from app.guardrails.local import guard
else:
    from app.guardrails.rails import initialize_rails, guard

from pydantic import BaseModel
from typing import Optional


app = FastAPI(title="Enterprise Agentic RAG API")


@app.on_event("startup")
def startup_event():
    if not settings.LOCAL_RAG:
        initialize_rails()


class QueryRequest(BaseModel):
    q: str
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
    return next(event["result"] for event in query_events(request) if "result" in event)


@app.post("/query/stream")
def stream_query(request: QueryRequest):
    lines = (json.dumps(event) + "\n" for event in query_events(request))
    return StreamingResponse(lines, media_type="application/x-ndjson",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


def query_events(request: QueryRequest):
    result = yield from run_query(request)
    yield {"result": result}


def run_query(request: QueryRequest):
    q = request.q
    thread_id = request.thread_id

    initial_state = {
        "messages": [{"role": "user", "content": q}],
        "current_query": q,
        "documents": [],
        "plan": ["Start"],
        "status": "Initializing Graph...",
    }
    config = {"configurable": {"thread_id": thread_id}}

    try:
        # Gate 1: NeMo Guardrails — blocks off-topic / jailbreaks
        yield {"progress": "Checking your question"}
        rail_fired, rail_response = guard(q)
        if rail_fired:
            logfire.info(f"Request blocked by guardrails | thread={thread_id}")
            return {
                "question": q,
                "answer": rail_response,
                "thought_process": ["Intent: Guardrails Fired", "Retrieval: Skipped"],
                "status": "Blocked by guardrails.",
                "sources": [],
            }

        # Gate 2: Semantic Cache — serve instantly if a similar query was answered before
        if os.getenv("USE_SEMANTIC_CACHE", "false").lower() == "true":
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

        # Store successful answer in semantic cache for future hits
        if os.getenv("USE_SEMANTIC_CACHE", "false").lower() == "true" and answer:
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
