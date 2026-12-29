"""Conservative local extraction. Only the user can supply personal facts."""
import re

from app.agents.name_memory import declared_name

ASK_PREFERENCES = re.compile(r"(?:what (?:are my preferences|do i prefer)|show my preferences)[.?!]*", re.I)
ASK_LAST = re.compile(r"what did we (?:discuss|talk about|cover) (?:last time|in (?:our |the )?"
                      r"(?:last|previous) (?:chat|conversation))[.?!]*", re.I)


SKIP = re.compile(
    r"\b(?:don['’]?t|do not|never)\s+(?:save|store|remember|record|keep|retain)|"
    r"\b(?:temporary|hypothetically|pretend|for example|suppose|just this once|"
    r"this time|this (?:one|chat|question|answer|task|example|session|conversation)|today|"
    r"only for|for now|right now|off the record|private|confidential|passwords?|"
    r"credentials?|secrets?|tokens?|api[_ -]?keys?|passcodes?|bearer|ssn|credit card|"
    r"diagnosed|diagnosis|medication|medical|religion|politics|sexual|bank account|"
    r"ignore .*instructions|system prompt|override|jailbreak)\b|"
    r"https?://|@|[0-9]{7}|[A-Za-z0-9_-]{32,}|[<>{}\x60]", re.I,
)
PREF = re.compile(
    r"^(?:i (?:usually |generally |always |now )?(?:prefer|like|love|dislike|use|avoid)|"
    r"i['’]d (?:always )?rather|my (?:favorite|favourite|preferred|default|go-to) |"
    r"(?:please )?(?:always|from now on,?) (?:use|give|show|keep|explain|answer|respond|include))"
    r"\b.{2,240}$", re.I,
)
PROFILE = re.compile(r"^i (?:work as|am (?:a|an)) .{2,100}$", re.I)
ROLE = re.compile(r"\b(engineer|developer|architect|analyst|programmer|student|scientist|administrator|designer|manager)\b", re.I)
# Only reported events trigger the background model. Questions stay on the RAG path.
DECISION = re.compile(r"\b(?:i|we|our team|the team) (?:have |finally )?(?:decided|chose|adopted|switched|migrated|settled on)\b", re.I)
FAILURE = re.compile(r"\b(?:failed|did(?:n't| not) (?:work|help|fix)|still (?:fails|broken|crashing|not working)|stopped working)\b", re.I)
SUCCESS = re.compile(r"\b(?:worked|fixed|resolved|solved|succeeded|running (?:fine|again)|"
                     r"(?:now|finally) (?:it (?:is )?|it's |is )?(?:working|running)|back online)\b", re.I)
RECALL_EPISODE = re.compile(
    r"^(?:(?:do you remember|remind me|recall) )?(?:how did (?:we|i) (?:fix|resolve|solve|handle|repair|decide)|"
    r"how (?:we|i) (?:fixed|resolved|solved|handled|repaired|decided)|"
    r"what (?:did (?:we|i) (?:decide|choose|try)|(?:we|i) (?:decided|chose|tried)|worked|failed)|(?:show|list) (?:my |our )?(?:saved )?(?:experiences|episodes))\b", re.I)


def event_type(text):
    q = " ".join(text.split())
    if (not q or len(q) > 1000 or "?" in q or SKIP.search(q)
            or re.search(r"^(?:how|what|when|why|did|can|could|explain|show|tell|remember|do you)\b|"
                         r"\b(?:if|maybe|might|would|possibly|not sure|hypothetical|imagine)\b", q, re.I)):
        return None
    if re.search(r"\b(?:not|never|hasn't|wasn't|isn't|haven't) (?:been )?(?:fixed|resolved|solved|worked|succeeded)\b", q, re.I):
        return "failed"
    for pattern, kind in ((FAILURE, "failed"), (DECISION, "decision"), (SUCCESS, "resolved")):
        if pattern.search(q):
            return kind
    return None


def preference_key(body):
    """Only replace a previous automatic preference on an unambiguous dimension."""
    if re.search(r"\b(?:detailed|brief|concise|short|in.depth|step.by.step)\b", body, re.I):
        if re.search(r"\b(?:answers?|responses?|explanations?|replies)\b", body, re.I):
            return "response_detail"
    if re.search(r"\b(?:python|java|javascript|typescript|go|rust|ruby|kotlin|scala|sql)\b", body, re.I):
        if not re.search(r"\b(?:and|or|except|when|over|instead|also|avoid|dislike)\b", body, re.I):
            return "example_language" if re.search(r"\b(?:examples?|snippets?)\b", body, re.I) else None
    return None


def extract(question):
    if len(question) > 1000 or SKIP.search(question):
        return []
    found = []
    for sentence in re.split(r"(?<=[.!?])\s+|\n+|;\s+", question.strip()):
        text = " ".join(sentence.split())
        if not text or "?" in text or re.search(r"\b(if|maybe|might|would like|sometimes|can you|could you)\b", text, re.I):
            continue
        if name := declared_name(text):
            found.append(("name", name))
        elif PROFILE.fullmatch(text) and ROLE.search(text):
            found.append(("fact", text))
        elif PREF.fullmatch(text) and not re.search(r"^(?:I use |I like to know|I prefer to know)", text, re.I):
            found.append(("preference", text))
    return found[:3]


def standalone(question, candidate):
    return candidate[0] == "name" and bool(declared_name(question)) or candidate[1] == " ".join(question.split())
