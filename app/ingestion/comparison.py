"""Upload-time comparison of guarded text. Similarity is advisory, never a reason to discard a file."""
from collections import OrderedDict
from dataclasses import dataclass
from hashlib import sha256
import re
from threading import Lock

import numpy as np

# Thresholds are retrieval heuristics, not probabilities of truth.
STRONG_CHUNK = 0.90
PASSAGE = 0.82
RELATED = 0.74
CACHE_LIMIT = 8192
_vectors = OrderedDict()
_lock = Lock()

# Compare explicit facts independently from embedding similarity.
NUMBER = re.compile(r"(?<!\w)[+-]?\d+(?:[.,:/-]\d+)*(?:%|\b)")
UNIT = re.compile(r"\b\d+(?:\.\d+)?\s*(?:(?:paid|business|working|vacation|leave|calendar)\s+){0,3}(days?|hours?|minutes?|seconds?|weeks?|months?|years?|"
                  r"gb|mb|tb|gib|mib|ms|usd|inr|dollars?|rupees?)\b", re.I)
WEEKDAY = re.compile(r"\b(?:mon|tues|wednes|thurs|fri|satur|sun)day\b", re.I)
NEGATIVE = re.compile(r"\b(?:not|never|cannot|forbidden|prohibited|disabled|disallowed|denied|banned|optional)\b|n't\b", re.I)
SCOPE = re.compile(r"\b(?:contractor|employee|staff|intern|manager|vendor|customer|student|permanent|temporary|"
                   r"part-time|full-time|external|internal|domestic|international)s?\b", re.I)
STOP = set("the are for with from this that they have must may all and each every their shall only has will can per".split())
ALIASES = {"vacation": "leave", "staff": "employee", "annual": "year", "yearly": "year", "mandatory": "required"}


def words(text):
    return {ALIASES.get(w, w) for w in
            (v.removesuffix("s") for v in re.findall(r"[a-z]{3,}", text.casefold())) if w not in STOP}


QUALIFIER = re.compile(r"\b(?:business|working|calendar|minimum|maximum|unpaid|before|after|except|only)\b", re.I)


def facts(text):
    return (tuple(NUMBER.findall(text)), tuple(u.lower().removesuffix("s") for u in UNIT.findall(text)),
            tuple(v.lower() for v in WEEKDAY.findall(text)), bool(NEGATIVE.search(text)),
            frozenset("employee" if s.lower()=="staff" else s.lower().removesuffix("s") for s in SCOPE.findall(text)),
            frozenset(q.lower() for q in QUALIFIER.findall(text)))


def vectors(texts, embed):
    # Cache by digest only. No filenames, text or owner records live in this bounded cache.
    keys = [sha256(t.encode()).digest() for t in texts]
    with _lock:
        found = {k: _vectors[k] for k in keys if k in _vectors}
        for k in found:
            _vectors.move_to_end(k)
    missing = {k: t for k,t in zip(keys,texts) if k not in found}
    entries = list(missing.items())
    for i in range(0, len(entries), 64):
        batch = entries[i:i+64]
        matrix = np.asarray(embed([text for _,text in batch]), dtype=np.float32)
        if matrix.ndim != 2 or len(matrix) != len(batch) or not np.isfinite(matrix).all():
            raise ValueError("Invalid comparison embeddings")
        matrix /= np.maximum(np.linalg.norm(matrix, axis=1, keepdims=True), 1e-12)
        with _lock:
            for (key,_), vector in zip(batch, matrix):
                found[key] = _vectors[key] = vector.copy()
            while len(_vectors) > CACHE_LIMIT:
                _vectors.popitem(last=False)
    return np.stack([found[k] for k in keys])


@dataclass
class Profile:
    identity: str
    chunks: np.ndarray
    lines: list[str]
    passages: np.ndarray


def profile(chunks, embed):
    unique = list(dict.fromkeys(chunks))
    # Inspect every chunk and split its paragraphs into claims. Overlap and repeated boilerplate
    # should not count as multiple independent matches.
    lines = list(dict.fromkeys(
        line.strip() for chunk in unique for line in re.split(r"\n+|(?<=[.!?])\s+", chunk)
        if line.strip() and not re.match(r"(?i)^(?:document|policy)\s+(?:id|number)\s*:", line.strip())
    )) or unique
    matrix = vectors(unique + lines, embed)
    return Profile("\n".join(unique), matrix[:len(unique)], lines, matrix[len(unique):])


def nearest(left, right):
    """Find both directions' best matches without allocating an entire document-pair matrix."""
    a = np.full(len(left), -2.0)
    b = np.full(len(right), -2.0)
    ai = np.zeros(len(left), dtype=int)
    bi = np.zeros(len(right), dtype=int)
    for i in range(0, len(left), 256):
        for j in range(0, len(right), 256):
            block = left[i:i+256] @ right[j:j+256].T
            for mat, start, offset, scores, indices in (
                    (block, i, j, a, ai), (block.T, j, i, b, bi)):
                region = slice(start, start + len(mat))
                pos = mat.argmax(axis=1)
                best = mat[np.arange(len(mat)), pos]
                update = best > scores[region]
                indices[region][update] = pos[update] + offset
                scores[region][update] = best[update]
    return np.clip(a,-1,1), np.clip(b,-1,1), ai, bi


def compare(incoming, previous):
    left, right, _, _ = nearest(incoming.chunks, previous.chunks)
    score = float((left.mean() + right.mean()) / 2)
    a, b, ai, bi = nearest(incoming.passages, previous.passages)
    pairs = dict.fromkeys([(i,int(j)) for i,j in enumerate(ai)] +
                          [(int(i),j) for j,i in enumerate(bi)])
    changes = []
    related = different = False
    for i,j in pairs:
        new, old = incoming.lines[i], previous.lines[j]
        if new == old:
            continue
        sim = float(incoming.passages[i] @ previous.passages[j])
        common = words(new) & words(old)
        if sim >= RELATED and len(common) >= 2:
            related = True
        if ai[i] != j or bi[j] != i:
            continue
        nf, of = facts(new), facts(old)
        if nf == of:
            continue
        different = True
        # A different population can legitimately have different entitlements.
        if nf[4] and of[4] and nf[4] != of[4]:
            continue
        same_template = NUMBER.sub("#",new.casefold()) == NUMBER.sub("#",old.casefold())
        if not same_template and (sim < RELATED or len(common) < 2):
            continue
        signals = [name for k,name in enumerate(("number","unit","weekday","negation or obligation"))
                   if nf[k] != of[k] and (k == 3 or (nf[k] and of[k]))]
        if signals and len(changes) < 3:
            changes.append(dict(previous=old[:1000], incoming=new[:1000], signals=signals))

    # Check coverage in both directions. A short copy of one paragraph is not a full duplicate.
    coverage = min(float((a >= PASSAGE).mean()), float((b >= PASSAGE).mean()))
    same_values = sorted(NUMBER.findall(" ".join(incoming.lines))) == sorted(NUMBER.findall(" ".join(previous.lines)))
    if changes:
        label = "potential_conflict"
    elif coverage == 1 and not different and same_values and score >= PASSAGE and (related or score >= STRONG_CHUNK):
        label = "semantic_duplicate"
    elif related or score >= STRONG_CHUNK or (max(a.max(),b.max()) >= STRONG_CHUNK and coverage >= 0.25):
        label = "complementary"
    else:
        label = "new"
    return dict(classification=label, similarity=round(score,4), coverage=round(coverage,4), changes=changes)
