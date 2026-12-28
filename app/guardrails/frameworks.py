"""Local privacy and policy boundaries. Never send scan text through a proxy."""
from contextlib import ExitStack
import logging
from pathlib import Path
from threading import Lock
import unicodedata

import httpx
import logfire
from anyio.from_thread import start_blocking_portal

from app.guardrails import policy

_lock = Lock()
_stack = ExitStack()
_runtime = None
_scanner = httpx.Client(base_url="http://127.0.0.1:5305", trust_env=False, timeout=12)


class Unavailable(RuntimeError):
    """No unverified content may proceed when a required check fails."""


def startup():
    global _runtime
    with _lock:
        if _runtime is not None:
            return
        from nemoguardrails import Guardrails, RailsConfig
        logging.getLogger("nemoguardrails.guardrails.iorails").setLevel(logging.WARNING)
        config = RailsConfig.from_content(yaml_content=Path(__file__).with_name("local_rails.yml").read_text("utf8"))
        engine = Guardrails(config, require_iorails=True)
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


def nemo_blocks(text, output=False):
    from nemoguardrails.rails.llm.options import RailType, RailStatus
    text = " ".join(normalize(text).split())
    messages = [{"role": "user", "content": "Document question" if output else text}]
    if output:
        messages.append({"role": "assistant", "content": text})
    try:
        startup()
        portal, engine = _runtime
        direction = RailType.OUTPUT if output else RailType.INPUT
        decision = portal.call(engine.check_async, messages, [direction])
        return decision.status != RailStatus.PASSED
    except Exception:
        raise Unavailable("NeMo policy check unavailable") from None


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


def issue(text, *, output=False):
    reason = policy.issue(text)
    if reason:
        return reason
    clean = normalize(text)
    if redact([clean])[0] != clean:
        return "sensitive"
    with logfire.span("NeMo output rails" if output else "NeMo input rails") as span:
        blocked = nemo_blocks(clean, output)
        span.set_attribute("blocked", blocked)
        return "instruction" if blocked else None


def passages(rows):
    rows = policy.safe_passages(rows)
    texts = [normalize(r["source"] + "\n" + r["content"]) for r in rows]
    masked = redact(texts)
    # Preserve exact source names. Exclude an unsafe legacy filename or passage.
    return [r for r, text, safe in zip(rows, texts, masked) if text == safe and not nemo_blocks(safe)]


def history(text):
    if not text or policy.issue(text) or nemo_blocks(text):
        return ""
    return redact([normalize(text)])[0]


def safe_memories(items):
    texts = [normalize(item["body"]) for item in items]
    return [item for item, text, masked in zip(items, texts, redact(texts))
            if text == masked and not policy.issue(text) and not nemo_blocks(text)]


def safe_contexts(documents):
    texts = [normalize(doc) for doc in documents]
    return all(text == masked and not policy.issue(text) and not nemo_blocks(text)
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
    if policy.issue(masked) or nemo_blocks(masked):
        raise ValueError("Potentially unsafe document content")
    return masked
