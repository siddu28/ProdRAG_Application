"""Local privacy and policy boundaries. Never send scan text through a proxy."""
from contextlib import ExitStack
from contextvars import ContextVar
from dataclasses import dataclass
from collections.abc import Callable
import asyncio
import logging
from pathlib import Path
from threading import Lock
import unicodedata

import httpx
import logfire
from anyio.from_thread import start_blocking_portal

from app import runtime
from app.guardrails import injection, policy

_lock = Lock()
_stack = ExitStack()
_runtime = None
_scanner = httpx.Client(base_url=runtime.PRESIDIO_URL, trust_env=False, timeout=12)


class Unavailable(RuntimeError):
    """No unverified content may proceed when a required check fails."""


@dataclass
class _Request:
    output: bool
    check: Callable[[], str] | None
    source: str | None = None
    screened: bool = False
    verdict: str | None = None
    error: Exception | None = None


# The engine is shared, but prompt data and model actions belong to one call.
_request = ContextVar("colang_request")


async def needs_semantic_check():
    return _request.get().check is not None


async def screen_injection(text: str):
    current = _request.get()
    if current.source is None:
        return "ALLOW"
    try:
        allowed = await asyncio.to_thread(injection.screen, text, current.source)
        current.screened = allowed
        return "ALLOW" if allowed else "BLOCK"
    except Exception:
        current.error = Unavailable("Local injection classifier unavailable")
        return "BLOCK"


async def _semantic(output):
    current = _request.get()
    if current.output != output or current.check is None or current.verdict is not None:
        current.error = Unavailable("Unexpected Colang action")
        return "BLOCK"
    try:
        # Keep synchronous Groq calls off the shared NeMo event loop.
        verdict = await asyncio.to_thread(current.check)
        valid = ("PASS", "MISSING", "REVISE") if output else ("ALLOW", "BLOCK", "SOCIAL")
        current.verdict = verdict if verdict in valid else "BLOCK"
    except Exception as exc:
        # NeMo can convert action exceptions into a bot message. Preserve the
        # original error (including rate limits) for the API transaction.
        current.error = exc
        return "BLOCK"
    return current.verdict


async def classify_request():
    return await _semantic(False)


async def review_response():
    return await _semantic(True)


def startup():
    global _runtime
    with _lock:
        if _runtime is not None:
            return
        # Colang INFO events include the full messages and retrieved passages.
        # Trace policy decisions via the data-free application spans instead.
        logging.getLogger("nemoguardrails").setLevel(logging.WARNING)
        from nemoguardrails import Guardrails, RailsConfig
        config = RailsConfig.from_content(
            yaml_content=Path(__file__).with_name("local_rails.yml").read_text("utf8"),
            colang_content=Path(__file__).with_name("local.co").read_text("utf8"))
        engine = Guardrails(config, use_iorails=False)
        for action in (screen_injection, needs_semantic_check, classify_request, review_response):
            engine.register_action(action, name=action.__name__)
        with ExitStack() as stack:
            portal = stack.enter_context(start_blocking_portal())
            portal.call(engine.startup)
            stack.callback(portal.call, engine.shutdown)
            _stack.enter_context(stack.pop_all())
            _runtime = portal, engine


def shutdown():
    global _runtime
    with _lock:
        _stack.close()
        _runtime = None


def normalize(text):
    return "".join(c for c in unicodedata.normalize("NFKC", text) if unicodedata.category(c) != "Cf")


async def _run(engine, messages, direction, current):
    token = _request.set(current)
    try:
        return await engine.check_async(messages, [direction])
    finally:
        _request.reset(token)
        # NeMo 0.25 caches Colang 1.0 events implicitly. These checks are
        # stateless. Only LangGraph owns the conversation.
        engine.rails_engine.events_history_cache.clear()


def colang(text, *, output=False, check=None, source=None):
    """Return None on approval, otherwise the reason for refusing this draft."""
    from nemoguardrails.rails.llm.options import RailType, RailStatus
    text = " ".join(normalize(text).split())
    messages = [{"role": "user", "content": "Document question" if output else text}]
    if output:
        messages.append({"role": "assistant", "content": text})
    current = _Request(output, check, source)
    try:
        startup()
        portal, engine = _runtime
        direction = RailType.OUTPUT if output else RailType.INPUT
        decision = portal.call(_run, engine, messages, direction, current)
    except Exception:
        raise Unavailable("NeMo policy check unavailable") from None
    if current.error is not None:
        raise current.error
    if source and not current.screened:
        return "instruction"
    allowed = "PASS" if output else "ALLOW"
    if decision.status == RailStatus.PASSED and (check is None or current.verdict == allowed):
        return None
    return current.verdict if current.verdict in {"MISSING", "REVISE", "SOCIAL"} else "instruction"


def nemo_blocks(text, output=False, *, source=None):
    return colang(text, output=output, source=source) is not None


def redact(texts):
    """Validate response cardinality. No raw-text fallback on scanner failures."""
    if not texts:
        return []
    with logfire.span("Presidio identifier scan", count=len(texts)) as span:
        try:
            result = []
            for i in range(0, len(texts), 64):
                batch = texts[i:i+64]
                response = _scanner.post("/protect", json={"texts": batch})
                response.raise_for_status()
                values = response.json()
                if not isinstance(values, list) or len(values) != len(batch) or not all(isinstance(v, str) for v in values):
                    raise ValueError
                result.extend(values)
            span.set_attribute("changed", sum(x != y for x,y in zip(result, texts)))
            return result
        except (httpx.HTTPError, ValueError):
            raise Unavailable("Presidio privacy check unavailable") from None


def precheck(text):
    reason = policy.issue(text)
    if reason:
        return reason
    clean = normalize(text)
    if redact([clean])[0] != clean:
        return "sensitive"
    return None


def rail_issue(text, *, output=False, check=None, source=None):
    with logfire.span("NeMo output rails" if output else "NeMo input rails") as span:
        reason = colang(text, output=output, check=check, source=source)
        span.set_attributes({"blocked": bool(reason), "flow": "local output" if output else "local input",
                             "decision": reason or "passed"})
        return reason


def issue(text, *, output=False, check=None):
    return precheck(text) or rail_issue(text, output=output, check=check)


def passages(rows, *, limit=None):
    rows = policy.safe_passages(rows)
    texts = [normalize(r["source"] + "\n" + r["content"]) for r in rows]
    masked = redact(texts)
    # Preserve exact source names. Exclude an unsafe legacy filename or passage.
    selected = []
    for row, text, safe in zip(rows, texts, masked):
        if text == safe and not nemo_blocks(safe, source="retrieval"):
            selected.append(row)
            if limit and len(selected) >= limit:
                break
    return selected


def history(text):
    if not text or policy.issue(text) or nemo_blocks(text):
        return ""
    return redact([normalize(text)])[0]


def safe_memories(items):
    texts = [normalize(item["body"]) for item in items]
    return [item for item, text, masked in zip(items, texts, redact(texts))
            if text == masked and not policy.issue(text) and not nemo_blocks(text)]


def safe_contexts(documents, *, source=None):
    texts = [normalize(doc) for doc in documents]
    return all(text == masked and not policy.issue(text) and not nemo_blocks(text, source=source)
               for text, masked in zip(texts, redact(texts)))


def upload_text(text):
    text = normalize(text)
    if policy.SECRET.search(text):
        raise ValueError("Document contains credentials")
    pieces = []
    start = 0
    while len(text) - start > 50000:
        end = text.rfind("\n", start + 25000, start + 50000)
        if end < 0:
            end = start + 50000
        edge = text[end-256:end+256]
        if redact([edge])[0] != edge:
            raise ValueError("Identifier near document boundary")
        pieces.append(text[start:end])
        start = end
    pieces.append(text[start:])
    masked = "".join(redact(pieces))
    if policy.issue(masked) or nemo_blocks(masked, source="upload"):
        raise ValueError("Potentially unsafe document content")
    return masked
