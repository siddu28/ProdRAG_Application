"""Account-scoped transcript recall, independent of curated memories."""
from dataclasses import dataclass
import re

import logfire

from app.services.automatic_memory import ASK_LAST
from app.guardrails.policy import issue
from app.services.retrieval.embedding import embed_query, embed_texts


@dataclass(frozen=True)
class Request:
    topic: str
    scope: str


PREFIX = re.compile(
    r"^(?:(?:can |could |do )?you (?:remember|recall) (?:if |whether )?)?"
    r"(?:(?:what |when |where )?(?:(?:do|did|have|had) (?:(?:we|i) )?|(?:we|i|we've|i've) )"
    r"(?:(?:previously|already|ever|earlier|before|recently) )*"
    r"(?:discuss(?:ed)?|talk(?:ed)?|cover(?:ed)?|chat(?:ted)?|ask(?:ed)?(?: you)?|"
    r"troubleshoot(?:ed)?|troubleshot|spoke|speak|mention(?:ed)?)|"
    r"(?:show|find|search)(?: me)? (?:my |our )?(?:past |previous |earlier |recent )?"
    r"(?:questions|conversations|chats|discussions)|"
    r"(?:do you remember|recall|remind me of) (?:our |my )?(?:past |previous |earlier )?"
    r"(?:discussion|conversation|chat))\b", re.I)
SCOPE = re.compile(r"\b(?:in |from |across )?(?:(?:my|our|a|the) )?"
                   r"(this|current|another|other|previous|earlier|past|last|all) (?:chats?|conversations?|sessions?)\b", re.I)
FILLER = re.compile(r"\b(?:previously|before|earlier|already|last time|so far|till now|recently|"
                    r"about|regarding|related to|on the topic of|in the past)\b", re.I)
PAST_DISCUSSION = re.compile(
    r"\b(?:discussed|talked about|chatted about|mentioned|asked about|covered)\b", re.I)
PAST_CONTEXT = re.compile(r"\b(?:previously|before|earlier|already|last time|in the past)\b", re.I)


def parse(question):
    q = " ".join(question.split()).strip(" .?!")
    if ASK_LAST.fullmatch(q):
        return Request("", "last")
    if len(q) > 320 or re.search(r"[?!;]|\b(?:and|then) (?:how|what|can|please|explain|show)\b", q, re.I):
        return None
    if re.match(r"^(?:we|i) (?:troubleshot|troubleshooted|discussed|mentioned|talked)\b", q, re.I) and "?" not in question:
        return None
    match = PREFIX.match(q)
    if match:
        rest = q[match.end():]
    elif (PAST_DISCUSSION.search(q) and (PAST_CONTEXT.search(q) or SCOPE.search(q))
          and ("?" in question or PAST_DISCUSSION.match(q))
          and not re.match(r"^(?:how|why|explain|solve|fix|troubleshoot)\b", q, re.I)):
        # Also accept topic-first questions such as "Were pods discussed earlier?"
        rest = re.sub(r"\b(?:was|were|has|been|we|ever)\b", " ", PAST_DISCUSSION.sub(" ", q), flags=re.I)
    else:
        return None
    marker = SCOPE.search(rest)
    scope = "all"
    if marker:
        word = marker[1].lower()
        scope = "current" if word in {"this", "current"} else "all" if word == "all" else "other"
    topic = " ".join(FILLER.sub(" ", SCOPE.sub(" ", rest)).strip(" ,.-").split())
    return Request(topic, scope)


# Compute stems over the complete user transcript before limiting the shortlist.
# Pair each question with its own reply even when multiple threads are active.
SEARCH = """
WITH turns AS (
    SELECT c.id AS thread, c.title, m.id, m.role, m.content,
           lead(m.metadata->>'status') OVER (PARTITION BY c.id ORDER BY m.id) AS reply
    FROM conversations c JOIN messages m ON m.conversation_id=c.id
    WHERE c.user_id=%(user)s
      AND (%(scope)s <> 'current' OR c.id=%(thread)s)
      AND (%(scope)s NOT IN ('other','last') OR c.id<>%(thread)s)
), questions AS (
    SELECT DISTINCT ON (lower(btrim(content))) id, thread, title, left(content, 500) AS question,
           tsvector_to_array(to_tsvector('english', content)) AS words
    FROM turns WHERE role='user' AND coalesce(reply,'') NOT IN
        ('Blocked by guardrails.', 'Assistant guidance', 'Conversation history')
    ORDER BY lower(btrim(content)), id DESC
), candidates AS (
    SELECT id, thread, title, question,
       ARRAY(SELECT unnest(words) INTERSECT
             SELECT unnest(tsvector_to_array(to_tsvector('english', %(topic)s)))) AS matches
    FROM questions
)
SELECT * FROM candidates ORDER BY cardinality(matches) DESC, id DESC LIMIT 80
"""


def rank(topic, rows):
    if not topic:
        return rows[:5]
    if not rows:
        return []
    scores = [0.] * len(rows)
    try:
        vector = embed_query(topic)
        passages = embed_texts([r["question"] for r in rows])
        scores = [sum(a*b for a, b in zip(vector, passage)) for passage in passages]
    except Exception:
        logfire.warning("History embeddings unavailable, using PostgreSQL matches")
    ranked = []
    for row, score in zip(rows, scores):
        terms = set(row["matches"])
        specific = terms - {"fix", "issu", "problem", "solv", "resolv", "error", "troubleshoot", "work"}
        if specific or score >= 0.84:
            ranked.append((len(terms), score, row))
    ranked.sort(key=lambda item: (item[0], item[1], item[2]["id"]), reverse=True)
    return [row for _, _, row in ranked[:5]]


def display(text):
    return re.sub(r"([\\\[\]*_\x60<>])", r"\\\1", " ".join(text.split()))


def recall(db, user, thread, request):
    with logfire.span("Search PostgreSQL conversation history", scope=request.scope) as span:
        rows = db.execute(SEARCH, dict(user=user, thread=thread, scope=request.scope,
                                       topic=request.topic)).fetchall()
        # Earlier versions routed some history checks to the document responder.
        rows = [r for r in rows if not parse(r["question"]) and not issue(r["question"]) and not issue(r["title"])]
        if request.scope == "last" and rows:
            rows = [r for r in rows if r["thread"] == rows[0]["thread"]]
        results = rank(request.topic, rows)
        span.set_attribute("history.matches", len(results))
        location = {"current": "this chat", "other": "your other chats", "last": "your last chat",
                    "all": "your saved chats"}[request.scope]
        if not results:
            return f"I couldn't find a matching question in {location}. Try another topic or phrase."
        lines = [f"I found these earlier messages in {location}."]
        for row in results:
            title = display(row["title"])
            question = display(row["question"][:240])
            lines.append(f"[{title}](?chat={row['thread']}) — {question}")
        return "\n\n".join(lines)
