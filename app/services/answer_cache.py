"""Bounded, per-conversation cache for standalone document questions."""
from collections import deque
from dataclasses import dataclass
import re
from threading import Lock
from time import monotonic

import numpy as np
import logfire
from app.services.retrieval.embedding import embed_query


@dataclass
class Entry:
    scope: tuple
    question: str
    vector: np.ndarray
    answer: str
    sources: list[str]
    expires: float


_entries = deque(maxlen=256)
_lock = Lock()
MIN_SCORE = 0.975
TTL = 900
FOLLOW_UP = re.compile(
    r"\b(it|its|this|that|those|they|them|their|he|she|his|her|these|above|previous|earlier|again|my|me|our|instead|now)\b", re.I
)


def eligible(question):
    return (4 <= len(question.split()) <= 80 and not FOLLOW_UP.search(question)
            and not question.lower().startswith(("and ", "what about ", "why ", "how about ")))


def keywords(question):
    # Preserve identifiers, negations and numbers. Similar vectors alone can
    # conflate e.g. different offices or versions of the same product.
    filler = {"a", "an", "the", "is", "are", "does", "do", "please", "can", "you", "explain",
              "describe", "what", "how", "in", "of", "for", "to", "tell", "about"}
    return sorted(w for w in re.findall(r"[\w.-]+", question.lower().rstrip(".?!")) if w not in filler)


def lookup(scope, question):
    with logfire.span("Semantic cache lookup"):
        with _lock:
            rows = [e for e in reversed(_entries) if e.scope == scope and e.expires > monotonic()]
        for entry in rows:
            if question.strip() == entry.question.strip():
                return entry, "exact", None
        vector = np.asarray(embed_query(question), dtype=np.float32)
        vector /= max(np.linalg.norm(vector), 1e-12)
        candidates = [(float(e.vector @ vector), e) for e in rows if keywords(e.question) == keywords(question)]
        if candidates:
            score, best = max(candidates, key=lambda pair: pair[0])
            logfire.info("Cache similarity", score=score)
            if score >= MIN_SCORE:
                return best, "semantic", None
        return None, "miss", vector


def save(scope, question, vector, answer, sources):
    with _lock:
        _entries.append(Entry(scope, question, vector, answer, sources, monotonic() + TTL))


def invalidate(workspace, thread=None):
    with _lock:
        for entry in _entries:
            if entry.scope[0] == workspace and (thread is None or entry.scope[1] == thread):
                entry.expires = 0
