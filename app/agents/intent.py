"""Local routing for the document assistant. Only narrow intents skip search."""
from functools import lru_cache
import re

import logfire

from app.agents.name_memory import is_name_request
from app.services import automatic_memory, history_search
from app.services.retrieval.embedding import embed_query, embed_texts

HELP = "I'm here to help with questions about your uploaded documents and the knowledge base. What would you like to look up?"
SOCIAL = re.compile(
    r"(?:(?:hi+|hello+|hey+|good (?:morning|afternoon|evening|night))(?: there)?(?:[,! ]+how are you)?|"
    r"how are you(?: doing)?|how's it going|who are you|what can you do|"
    r"(?:thanks|thank you)(?: so much| a lot| for (?:that|your help))?|"
    r"ok(?:ay)?(?: thanks)?|great|bye|goodbye|(?:please )?tell me a joke|make me laugh)[.!? ]*", re.I)
PROFILE = re.compile(r"(?:what do you (?:know|remember) about me|show my (?:saved )?memories|"
                     r"(?:please )?remember my name)[.?!]*", re.I)
FOLLOW = re.compile(r"\b(it|its|this|that|those|these|they|them|their|he|she|his|her|above|previous|"
                    r"earlier|again|instead|same|more details|elaborate|continue|last time|before)\b|"
                    r"^(?:and |what about |how about |why\b|give (?:me )?an example)", re.I)
MULTI = re.compile(r"\?\s*\w|\b(?:and|then|also)\s+(?:how|why|what|when|where|explain|compare|list|show|describe)\b", re.I)
EXAMPLES = ("Hello there", "Thank you very much", "How are you doing today", "Nice to meet you",
            "Thanks for your help", "Have a nice day", "Tell me a joke")


@lru_cache(maxsize=1)
def social_vectors():
    return embed_texts(list(EXAMPLES))


def fixed(question):
    q = " ".join(question.split())
    if SOCIAL.fullmatch(q):
        return "help"
    if (automatic_memory.RECALL_EPISODE.search(q) or automatic_memory.event_type(q)
            or is_name_request(q) or PROFILE.fullmatch(q) or history_search.parse(q)
            or automatic_memory.ASK_PREFERENCES.fullmatch(q)):
        return "memory"
    candidates = automatic_memory.extract(q)
    if len(candidates) == 1 and automatic_memory.standalone(q, candidates[0]):
        return "memory"
    statement = re.sub(r"^(?:please )?remember (?:that )?", "", q, flags=re.I)
    if statement != q and re.fullmatch(r"I (?:prefer|like|usually use|work as) [\w ,+-]{2,160}[.!]?", statement, re.I):
        if automatic_memory.extract(statement):
            return "memory"
    if MULTI.search(q):
        return "multi"


def classify(question):
    """Original rules baseline, also available for rollback."""
    q = " ".join(question.split())
    mode = fixed(q)
    if mode:
        return mode
    # Only consider short social utterances. A greeting prefix must never hide a question.
    if len(q.split()) <= 8 and re.fullmatch(
            r"(?:hello|hi|hey|thanks|thank|nice|good|have|many|how|appreciate|i appreciate)"
            r"(?: (?:you|your|are|doing|so|very|much|a|to|meet|nice|day|today|help|for|"
            r"thanks|there|kindly|friend|well|great|helpful|morning|evening|again|all|the))+[!?.]*", q, re.I):
        try:
            vector = embed_query(q)
            score = max(sum(a*b for a, b in zip(vector, ref)) for ref in social_vectors())
            logfire.info("Local social intent similarity", score=score)
            if score >= 0.90:
                return "help"
        except Exception:
            logfire.warning("Local intent embeddings unavailable")
    return "follow_up" if FOLLOW.search(q) else "direct"
