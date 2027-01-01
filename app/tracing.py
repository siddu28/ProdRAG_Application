from contextvars import ContextVar
import os
from time import perf_counter
import logfire


def configure(service):
    token = os.getenv("LOGFIRE_TOKEN")
    logfire.configure(token=token, send_to_logfire=bool(token), service_name=service,
                      inspect_arguments=False, console=False)


usage = ContextVar("usage", default=None)


def skip_http_trace(scope):
    """Avoid duplicate HTTP spans for traced pipelines and Streamlit history reads."""
    path = scope.get("path", "").rstrip("/")
    if scope.get("method") == "GET":
        return path in {"/conversations", "/memories"} or path.startswith(("/conversations/", "/health/"))
    return scope.get("method") == "POST" and path in {"/query", "/query/stream", "/documents"}


def describe_question(span, result):
    # Use only structured routing data. Keep user text out of trace titles.
    count = len(result["sources"])
    status = result["status"]
    if status == "error":
        route = "Error"
        span.set_level("error")
    elif status == "Blocked by guardrails.":
        route = "Guardrails blocked request"
    elif status == "Insufficient evidence":
        route = "Insufficient evidence"
    elif result.get("cache") or status == "Served from cache.":
        route = f"{result.get('cache', 'answer').title()} cache hit"
    elif "Context Retrieved" in (result.get("thought_process") or []):
        steps = result.get("steps", [])
        method = "Hybrid RRF" if any("combining ranks with RRF" in step for step in steps) else "Dense"
        ranker = next((step for step in steps if step.startswith("Reranking with")), "")
        route = " / ".join(filter(None, ("Qdrant", method, ranker, f"{count} chunks")))
    elif status in {"Account memory", "Assistant guidance", "Conversation history"}:
        route = status
    else:
        route = "Conversation memory"
    span.message = f"RAG question · {route} · {result['seconds']:.2f}s"
    span.set_attributes({"rag.route": route, "rag.chunks": count, "rag.steps": result["steps"],
                         "rag.episodes": result.get("episode_count", 0),
                         "rag.cache": result.get("cache") or "not served",
                         "rag.retrieval": "Context Retrieved" in (result.get("thought_process") or []),
                         "rag.model_calls": result["calls"], "rag.tokens": result["tokens"]})


def invoke(model, prompt, stage):
    with logfire.span("Model completion", stage=stage) as span:
        stats = usage.get()
        start = perf_counter()
        try:
            result = model.invoke(prompt)
        finally:
            if stats is not None and "timings" in stats:
                stats["timings"]["model_ms"] += round((perf_counter() - start)*1000, 2)
        span.set_attribute("gen_ai.response.model", result.response_metadata.get("model_name", "unknown"))
        counts = result.usage_metadata or {}
        total = counts.get("total_tokens", 0)
        span.set_attribute("gen_ai.usage.input_tokens", counts.get("input_tokens", 0))
        span.set_attribute("gen_ai.usage.output_tokens", counts.get("output_tokens", 0))
        if stats is not None:
            stats["calls"] += 1
            stats["tokens"] += total
        return result.content
