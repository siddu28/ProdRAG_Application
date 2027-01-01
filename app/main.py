import asyncio
from time import perf_counter
from uuid import UUID
import anyio
import logfire
from opentelemetry import trace
from app.agents.name_memory import is_name_request
from app.agents.state import prompt_memory, thread_history
import os
import json
from app.config import settings
from app import runtime
from app.gateway.groq_pool import GroqUnavailable
from app.tracing import configure, usage, skip_http_trace, describe_question

configure("enterprise-rag")

from fastapi import FastAPI, Response, Depends, HTTPException
from fastapi.responses import StreamingResponse
from app.agents.graph import rag_agent
if settings.LOCAL_RAG:
    from app.agents import intent, semantic_router
    from app.guardrails import frameworks, policy
    from app.guardrails.local import guard
    from app.ingestion.uploads import router, workspace_key
    from app.accounts import current_user, router as accounts
    from app.administration import router as administration
    from app import invitations
    from app.ingestion.reviews import router as reviews
    from app.services import database, limits, recovery, health
    from app.services.retrieval.embedding import query_scope
    from app.services import audit, chat_memory, automatic_memory, history_search, episodic, freshness
    from app.memories import router as memories
    from app.agents.graph import workflow
    from langgraph.checkpoint.postgres import PostgresSaver
    from app.services import answer_cache
else:
    from app.guardrails.rails import initialize_rails, guard

    def current_user():
        return None

from pydantic import BaseModel, Field
from typing import Optional


app = FastAPI(title="Enterprise Agentic RAG API", telemetry={"exclude": skip_http_trace})


if settings.LOCAL_RAG:
    async def dependency_unavailable(request, exc):
        from fastapi.responses import JSONResponse
        failure = recovery.failed_turn(exc)
        audit.annotate(failure=failure["error_code"])
        return JSONResponse(status_code=503, content={"detail": "A required service is temporarily unavailable.",
                            "code": failure["error_code"]}, headers={"Cache-Control": "no-store"})

    for error_type in (*recovery.DATABASE_ERRORS, frameworks.Unavailable, recovery.ApiException,
                       recovery.RedisError, recovery.APIError, GroqUnavailable):
        app.add_exception_handler(error_type, dependency_unavailable)

    app.include_router(health.routes(current_user))
    app.include_router(router)
    app.include_router(accounts)
    app.add_middleware(audit.AuditMiddleware)
    app.include_router(audit.routes(current_user))
    app.include_router(administration)
    app.include_router(invitations.routes(current_user))
    app.include_router(reviews)
    app.include_router(memories)


@app.on_event("startup")
def startup_event():
    if settings.LOCAL_RAG:
        if settings.HYBRID:
            from app.services.retrieval.hybrid import validate_index
            from app.services.retrieval.qdrant_service import client
            validate_index(client, initialize=os.getenv("RAG_INIT_EMPTY_INDEX") == "true")
        frameworks.startup()
        if settings.WARM_MODELS:
            from app.services.warmup import warm_models
            warm_models()
        database.start()
        episodic.start()
        rag_agent.checkpointer.setup()
        if settings.CACHE_ENABLED:
            try:
                answer_cache.ensure_index()
            except Exception:
                logfire.warning("Redis unavailable at startup")
    else:
        initialize_rails()


@app.on_event("shutdown")
def shutdown():
    if settings.LOCAL_RAG:
        episodic.stop()
        frameworks.shutdown()
        database.pool.close()


class QueryRequest(BaseModel):
    q: str = Field(min_length=1, max_length=16000, pattern=r"\S")
    thread_id: Optional[str] = "default_user"


def authorized_thread(request: QueryRequest, user=Depends(current_user)):
    if settings.LOCAL_RAG:
        try:
            thread = UUID(request.thread_id or "")
        except ValueError:
            raise HTTPException(422, "Create a conversation first.") from None
        with database.pool.connection() as db:
            database.require_permission(db, user, "chat.ask")
            database.require_permission(db, user, "documents.read")
            database.owned(db, user, thread)
        request.thread_id = str(thread)
        # Request-scoped yield dependencies stay alive through the last streaming chunk.
        with limits.admission("chat", user):
            yield user
    else:
        yield user


@app.get("/")
def home():
    return {"message": "Enterprise LangGraph RAG API is live.",
            "registration": settings.LOCAL_RAG and runtime.REGISTRATION_OPEN,
            "production": runtime.PRODUCTION}


@app.get("/graph")
def get_graph_image():
    try:
        png_bytes = rag_agent.get_graph().draw_mermaid_png()
        return Response(content=png_bytes, media_type="image/png")
    except Exception as e:
        logfire.warning("Graph rendering unavailable", kind=type(e).__name__)
        raise HTTPException(503, "Graph rendering unavailable.") from None


@app.post("/query")
def query(request: QueryRequest, user=Depends(authorized_thread)):
    return execute(request, lambda event: None, user)


@app.post("/query/stream")
async def stream_query(request: QueryRequest, user=Depends(authorized_thread)):
    # Keep a complete query on one worker so spans share the same trace context.
    async def lines():
        queue = asyncio.Queue()
        loop = asyncio.get_running_loop()

        def send(event):
            loop.call_soon_threadsafe(queue.put_nowait, event)

        def worker():
            try:
                send({"result": execute(request, send, user)})
            except Exception as exc:
                if not settings.LOCAL_RAG:
                    raise
                result = recovery.failed_turn(exc)
                audit.annotate(failed=True, failure=result["error_code"])
                send({"result": result})
            finally:
                send(None)

        async with anyio.create_task_group() as group:
            group.start_soon(anyio.to_thread.run_sync, worker)
            while (event := await queue.get()) is not None:
                yield json.dumps(event) + "\n"

    return StreamingResponse(lines(), media_type="application/x-ndjson",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


def execute(request, send, user):
    with logfire.span("RAG question", _tags=["rag"]) as span:
        try:
            result = execute_turn(request, send, user)
        except Exception as exc:
            if not settings.LOCAL_RAG:
                raise
            result = recovery.failed_turn(exc)
        if settings.LOCAL_RAG:
            if result["status"] == "error":
                category = result.get("error_code", "internal")
                span.set_attribute("rag.failure", category)
                audit.annotate(failure=category)
                ctx = trace.get_current_span().get_span_context()
                if ctx.is_valid:
                    result.setdefault("trace_id", trace.format_trace_id(ctx.trace_id))
            audit.annotate(resource=UUID(request.thread_id), trace_id=result.get("trace_id"),
                           blocked=result["status"] in (policy.BLOCKED, "Restricted"), failed=result["status"] == "error",
                           chunks=len(result.get("sources", [])), cache=result.get("cache") or "none")
        describe_question(span, result)
        return result


def execute_turn(request, send, user):
    if not settings.LOCAL_RAG:
        return run_turn(request, send, user, rag_agent, "")
    with logfire.span("Input and memory guardrails") as span:
        reason = frameworks.precheck(request.q)
        span.set_attribute("decision", reason or "allow")
        if reason:
            answer = ("Please remove private contact details or credentials before sending your question."
                      if reason == "sensitive" else "I can help with your own documents and shared knowledge base.")
            return dict(question=policy.REDACTED, answer=answer, status=policy.BLOCKED,
                        steps=["Input guardrails"], thought_process=["Retrieval: Skipped"], sources=[],
                        calls=0, tokens=0, seconds=0)
    revision = database.revision(user)
    with database.turn(user, request.thread_id) as db:
        # Persist LangGraph checkpoints and the readable transcript atomically.
        agent = workflow.compile(checkpointer=PostgresSaver(db))
        context_token = prompt_memory.set("")
        history_token = thread_history.set("")
        try:
            result = run_turn(request, send, user, agent, revision, db)
        finally:
            prompt_memory.reset(context_token)
            thread_history.reset(history_token)
        if result["status"] == "error":
            from psycopg import Rollback
            raise Rollback()
        if result["status"] == policy.BLOCKED:
            result["question"] = policy.REDACTED
            return result
        dependencies = result.get("_document_scope")
        if dependencies and not set(dependencies).issubset(freshness.accessible_ids(db, user)):
            from psycopg import Rollback
            result = dict(question=request.q, answer=freshness.HIDDEN, status="Restricted", sources=[],
                          steps=["Source access changed"], seconds=result["seconds"], calls=result["calls"],
                          tokens=result["tokens"])
            raise Rollback()
        with logfire.span("Save conversation to PostgreSQL"):
            message_id = database.record(db, request.thread_id, request.q, result)
    result.pop("_document_scope", None)
    if result.get("review_episode"):
        recovery.optional("episode scheduling", episodic.submit, user, request.thread_id, message_id)
    pending = result.pop("_cache_write", None)
    if pending:
        with logfire.span("Store answer in Redis"):
            recovery.optional("answer cache write", answer_cache.save, *pending)
    return result


def run_turn(request, send, user, agent, revision, db=None):
    started = perf_counter()
    steps = []
    stats = {"calls": 0, "tokens": 0}
    if settings.LOCAL_RAG:
        stats["timings"] = dict(model_ms=0, embedding_ms=0, embedding_calls=0, embedding_reuses=0)
        vector_token = query_scope.set(({}, stats["timings"]))
    token = usage.set(stats)
    try:
        with logfire.span("Answer question", model=settings.LOCAL_GROQ_MODEL if settings.LOCAL_RAG else "gateway") as span:
            events = run_query(request, user, agent, revision, db)
            while True:
                try:
                    event = next(events)
                except StopIteration as done:
                    result = done.value
                    break
                steps.append(event["progress"])
                send(event)
            result.update(steps=steps, seconds=round(perf_counter() - started, 2), **stats)
            span.set_attributes(stats.get("timings", {}))
            context = trace.get_current_span().get_span_context()
            if context.is_valid:
                result["trace_id"] = trace.format_trace_id(context.trace_id)
            logfire.info("Answer complete", status=result["status"], chunks=len(result["sources"]),
                         seconds=result["seconds"], model_calls=stats["calls"], total_tokens=stats["tokens"])
            return result
    finally:
        usage.reset(token)
        if settings.LOCAL_RAG:
            query_scope.reset(vector_token)


def run_query(request, user, agent, revision, db):
    q = request.q
    thread_id = request.thread_id
    workspace = workspace_key(user) if settings.LOCAL_RAG else ""
    scope = (user, thread_id, revision)
    vector = None

    initial_state = {
        "messages": [{"role": "user", "content": q}],
        "current_query": q,
        "search_queries": [],
        "workspace": workspace,
        "documents": [],
        "conflict": None,
        "reference_note": None,
        "library_meta": {},
        "source_versions": [],
        "plan": ["Start"],
        "status": "Initializing Graph...",
    }
    config = {"configurable": {"thread_id": thread_id}}

    try:
        yield {"progress": "Checking your question"}
        mode = None
        if db is not None:
            yield {"progress": "Screening your question for prompt injection"}
            if frameworks.rail_issue(q, source="chat"):
                return dict(question=policy.REDACTED, answer="I couldn't clear this request for safety. Please rephrase it.",
                            status=policy.BLOCKED, sources=[], thought_process=["Retrieval: Skipped"])
            with logfire.span("Local intent router") as span:
                decision = semantic_router.route(q)
                mode = decision.mode
                span.message = f"Local intent router · {mode}"
                span.set_attributes({"rag.intent": decision.label, "router.source": decision.source,
                                     "router.score": decision.score, "router.margin": decision.margin})
            yield {"progress": f"Intent: {decision.label} ({decision.source})"}
            with logfire.span("Check guardrails"):
                # Without personal uploads the existing topic policy still applies.
                rail_status = None if revision or mode in {"help", "memory"} else guard(q, mode=mode)
                rail_fired, rail_response = bool(rail_status), intent.HELP
            if not rail_fired and mode == "help":
                yield {"progress": "Using the document assistant introduction"}
                return {"question": q, "answer": intent.HELP, "status": "Assistant guidance",
                        "thought_process": ["Predefined reply", "Retrieval: Skipped"], "sources": []}
            if not rail_fired and decision.label == "clarify":
                reason = ("I couldn't classify that request right now. " if decision.source == "unavailable" else "")
                return {"question": q, "answer": reason + semantic_router.CLARIFICATION, "status": "Assistant guidance",
                        "thought_process": ["Clarify intent", "Retrieval: Skipped"], "sources": []}
        else:
            rail_status = "Blocked by guardrails."
            with logfire.span("Check guardrails"):
                rail_fired, rail_response = guard(q)
        if rail_fired:
            logfire.info("Guardrail decision", outcome=rail_status)
            return {
                "question": q,
                "answer": rail_response,
                "thought_process": [rail_status, "Retrieval: Skipped"],
                "status": rail_status,
                "sources": [],
            }

        personal = is_name_request(q)
        suggestion = None
        automatic = False
        captured = []
        if db is not None:
            if mode == "memory" and (history_request := decision.history_request(q)):
                yield {"progress": "Reading your previous question from this chat"
                       if history_request.scope == "previous_question" else "Searching your saved conversation history"}
                answer = history_search.recall(db, user, thread_id, history_request)
                if frameworks.issue(answer, output=True):
                    answer = "I couldn't safely display the matching messages."
                return {"question": q, "answer": answer, "status": "Conversation history",
                        "history_scope": history_request.scope,
                        "thought_process": ["Search saved questions", history_request.scope], "sources": []}
            yield {"progress": "Loading conversation and account memory"}
            with logfire.span("Load account memory"):
                version, items = chat_memory.load_profile(db, user)
                memory_scope = {}
                if settings.TOKEN_INDEX and any(m["kind"] == "episode" for m in items):
                    memory_stamp, memory_scope = freshness.snapshot(db, user)
                    filtered = freshness.current_items(items, memory_stamp)
                    audit.annotate(hidden_episodes=len(items)-len(filtered))
                    items = filtered
                items = frameworks.safe_memories(items)
                scope = (user, thread_id, f"{revision}.{version}")
                read_request = {"name": "What is my name?", "preferences": "What are my preferences?",
                                "profile": "What do you know about me?"}.get(decision.label)
                direct = chat_memory.handle_request(db, user, thread_id, items, read_request or q)
                if decision.label == "name" and not direct:
                    direct = ("I don't have a saved name for you yet. What should I call you?", None)
                automatic = db.execute("SELECT auto_memory FROM users WHERE id=%s", (user,)).fetchone()["auto_memory"]
                recalling = not direct and (decision.label == "episode" or automatic_memory.RECALL_EPISODE.search(q))
                if recalling:
                    direct = (episodic.recall(items, user, q), None)
                review = bool(not direct and automatic_memory.event_type(q))
                if review:
                    direct = ("Thanks for the update. I'll check whether to save this experience in the background."
                              if automatic else "Thanks for the update. Automatic memory is off.", None)
                if automatic and not direct:
                    candidates = automatic_memory.extract(q)
                    if candidates:
                        captured = chat_memory.auto_save(db, user, thread_id, candidates, items)
                        if captured:
                            items = chat_memory.list_items(db, user)
                            if settings.TOKEN_INDEX:
                                items = freshness.current_items(items, freshness.snapshot(db, user)[0])
                            items = frameworks.safe_memories(items)
                        personal = True
                        if "?" not in q and len(candidates) == 1 and automatic_memory.standalone(q, candidates[0]):
                            kind, body = candidates[0]
                            if captured:
                                direct = (f"I’ll remember your name as {body} across chats." if kind == "name"
                                          else "I’ve saved that for future chats. You can change it in Manage memories.",
                                          body if kind == "name" else None)
                suggestion = chat_memory.suggest(q)
                if mode == "memory" and not direct and not is_name_request(q):
                    if any(m["body"].casefold() == q.strip().casefold() for m in items):
                        direct = ("That is already in your saved memories.", None)
                    else:
                        direct = ("I’ll keep that in this conversation. You can save it in Manage memories.", None)
                if direct:
                    answer, name = direct
                    if frameworks.issue(answer, output=True):
                        answer, name = "I couldn't safely display this memory.", None
                    if name:
                        initial_state["conversation_name"] = name
                    initial_state["messages"].append({"role": "assistant", "content": answer})
                    initial_state.update(final_answer=answer, status="Account memory", plan=["Account memory"])
                    agent.update_state(config, initial_state, as_node="responder")
                    return {"question": q, "answer": answer, "status": "Saved experiences" if recalling else "Account memory", "automatic": captured,
                            "_document_scope": freshness.document_scope(memory_scope) if recalling else [],
                            "review_episode": review and automatic,
                            "thought_process": ["Account memory"], "sources": [], "suggestion": suggestion}
                personal = personal or bool(suggestion or chat_memory.RECALL.search(q))

        historical = False
        snapshot = None
        initial_state["period_groups"] = []
        if db is not None and settings.TOKEN_INDEX and mode != "memory":
            from app.services.retrieval import temporal
            with logfire.span("Resolve document validity") as span:
                try:
                    labels, groups = temporal.plan(db, user, q)
                except ValueError as exc:
                    return dict(question=q, answer=str(exc), status="Clarify document date", sources=[],
                                thought_process=["Check requested period"])
                historical = labels != ["current"]
                span.set_attributes({"periods": labels, "groups": len(groups)})
            yield {"progress": "Checking document validity for " + " and ".join(labels)}
            if not groups:
                return dict(question=q, answer=temporal.MISSING, status="No eligible version", sources=[],
                            thought_process=["No published version for this period"])
            initial_state["visible_versions"] = sorted(groups[0])
            if historical:
                initial_state["period_groups"] = groups
            snapshot, initial_state["library_meta"] = freshness.snapshot(db, user, groups)
            if historical:
                snapshot = "historical"
            scope = (user, thread_id, f"{scope[2]}.{snapshot}")
        if settings.CACHE_ENABLED and not historical and mode == "direct" and not personal and answer_cache.eligible(q):
            yield {"progress": "Checking the semantic cache"}
            try:
                cached, kind, vector = answer_cache.lookup(scope, q)
            except Exception as exc:
                logfire.warning("Semantic cache unavailable", kind=type(exc).__name__)
                cached, kind = None, "unavailable"
            logfire.info("Cache decision", outcome=kind)
            if cached and (not cached.sources or not frameworks.safe_contexts(cached.sources, source="retrieval")
                           or frameworks.issue(cached.answer, output=True)
                           or policy.output_issue(cached.answer, cached.sources)):
                logfire.warning("Rejected cached answer during output validation")
                cached = None
            if cached:
                audit.annotate(source_versions=getattr(cached, "versions", []))
                yield {"progress": f"Reusing an {kind} match" if kind == "exact" else "Reusing a semantic match"}
                initial_state.update(documents=cached.sources, final_answer=cached.answer,
                                     plan=["Cache hit"], status="Served from cache.")
                initial_state["messages"].append({"role": "assistant", "content": cached.answer})
                agent.update_state(config, initial_state, as_node="responder")
                return {"question": q, "answer": cached.answer, "cache": kind,
                        "source_snapshot": snapshot,
                        "_document_scope": freshness.document_scope(initial_state["library_meta"]),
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
        episodes = []
        if db is not None:
            initial_state["search_mode"] = mode
            if mode != "memory":
                with logfire.span("Check document memory freshness") as span:
                    eligible = freshness.current_items(items, snapshot) if snapshot else items
                    span.set_attribute("excluded", len(items) - len(eligible))
                    if len(eligible) < len(items):
                        yield {"progress": "Excluding historical document answers from memory"}
                    items = eligible
                    history = frameworks.history(chat_memory.rolling_history(
                        db, thread_id, "exclude-document-history" if historical else snapshot))
                    thread_history.set(history)
                facts, episodes = chat_memory.context(items, user, q)
                prompt_memory.set(f"Saved account facts: {facts}\nSaved experiences: {episodes}\n"
                                  f"Current chat:\n{history}")
        yield {"progress": {"direct": "Searching documents directly", "follow_up": "Rewriting your follow-up",
                            "multi": "Planning a multi-part search", "memory": "Checking your name"}
               .get(mode, "Planning the response")}
        final_output = {}
        for mode, value in agent.stream(
            initial_state, config=config, stream_mode=["custom", "values"]
        ):
            if mode == "custom":
                yield {"progress": value}
            else:
                final_output = value

        answer = final_output.get("final_answer", "")

        pending = {}
        versions = sorted(set(filter(None, final_output.get("source_versions", []))))
        if db is not None:
            audit.annotate(source_versions=versions)
        if vector is not None and answer and final_output.get("documents") and not final_output.get("conflict"):
            pending["_cache_write"] = (scope, q, vector, answer, final_output["documents"], versions)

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
            "suggestion": suggestion,
            "automatic": captured,
            "episode_count": len(episodes),
            "source_snapshot": snapshot,
            "_document_scope": freshness.document_scope(initial_state["library_meta"]) if db is not None else [],
            "conflict": final_output.get("conflict"),
            "reference_note": final_output.get("reference_note"),
            **pending,
            "thought_process": final_output.get("plan"),
            "status": final_output.get("status"),
            "sources": final_output.get("documents", []),
        }

    except GroqUnavailable as error:
        if settings.LOCAL_RAG:
            audit.annotate(limit=error.reason, retry_after=error.seconds)
        logfire.warning("Model request deferred", reason=error.reason, retry_seconds=error.seconds)
        return {"question": q, "answer": str(error), "status": "error", "sources": [], "error_code": error.reason,
                "thought_process": ["Groq rate limit"], "retry_after": error.seconds}
    except Exception as e:
        if settings.LOCAL_RAG:
            return recovery.failed_turn(e)
        logfire.exception("Backend execution failed")
        return {
            "question": q,
            "answer": "I apologize, but I encountered an internal error. Please try again.",
            "thought_process": ["Error encountered during execution."],
            "status": "error",
            "sources": [],
        }
