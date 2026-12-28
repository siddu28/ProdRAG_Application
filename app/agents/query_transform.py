"""Bounded document search planning. Keep the original question for the responder."""
import re
from app.guardrails.policy import issue

TERMS = {"K8S": "Kubernetes", "HPA": "Horizontal Pod Autoscaler", "VPA": "Vertical Pod Autoscaler",
         "NUMA": "non-uniform memory access", "SVM": "support vector machine",
         "OLAP": "online analytical processing", "EPT": "extended page tables"}
TERM = re.compile(r"(?<![\w.-])(" + "|".join(TERMS) + r")(?![\w-]|\.\w)", re.I)
IDENTIFIER = re.compile(r'\x60[^\x60\n]+\x60|"[^"\n]+"|--[\w-]+(?:=[\w,.-]+)?|'
                        r'\b(?:[A-Z]{2,}\d*|[\w.-]*\d[\w.-]*|[\w]+(?:[-_./][\w]+)+|[a-z]+[A-Z]\w*)\b')
NEGATIVE = re.compile(r"\b(?:not|never|without|except|exclude|cannot|no)\b|n't\b", re.I)
STOP = set("what which when how why where who and the are for with can does did this that from about their them its they".split())


def expand(question):
    terms = dict.fromkeys(TERMS[m.upper()] for m in TERM.findall(question))
    additions = [t for t in terms if t.casefold() not in question.casefold()]
    return question + " (" + ", ".join(additions) + ")" if additions else question


def keywords(text):
    return set(re.findall(r"[a-z]{3,}", text.lower())) - STOP


def validate(question, history, proposed, mode):
    """Reject dropped constraints and invented identifiers as a group."""
    queries = []
    for line in proposed.splitlines():
        line = re.sub(r"^(?:[-*]|\d+[.)])\s+", "", line.strip())
        if not line or line.upper() == "CONVERSATIONAL":
            continue
        if line.casefold() not in {q.casefold() for q in queries}:
            queries.append(line)
        if len(queries) == (3 if mode == "multi" else 1):
            break
    combined = " ".join(queries)
    if not queries or any(len(q) > 512 or issue(q) for q in queries):
        return []
    if set(IDENTIFIER.findall(question)) - set(IDENTIFIER.findall(combined)):
        return []
    if set(IDENTIFIER.findall(combined)) - set(IDENTIFIER.findall(question + "\n" + history)):
        return []
    if bool(NEGATIVE.search(question)) != bool(NEGATIVE.search(combined)):
        return []
    if keywords(question) and not keywords(question).intersection(keywords(combined)):
        return []
    if mode == "multi" and any(not keywords(q).intersection(keywords(question + " " + history))
                               for q in queries):
        return []
    if mode == "follow_up" and history and re.search(r"\b(it|this|they|that|its|them)\b", question, re.I):
        if not (keywords(history) - keywords(question)).intersection(keywords(combined)):
            return []
    return queries
