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
SOLVED = re.compile(r"^(?:I|we) (?:fixed|resolved|solved) .{6,300} (?:by|using|with) .{3,350}$", re.I)
UNCERTAIN = re.compile(r"insufficient|not enough (?:information|context)|no relevant|"
                       r"(?:do|does|did) not (?:contain|mention|include|specify|cover)|"
                       r"(?:can['’]t|cannot|unable to) (?:answer|find|determine|provide)|"
                       r"don['’]t know|not (?:provided|mentioned|available)", re.I)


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
        elif SOLVED.fullmatch(text):
            found.append(("episode", text))
        elif PROFILE.fullmatch(text) and ROLE.search(text):
            found.append(("fact", text))
        elif PREF.fullmatch(text) and not re.search(r"^(?:I use |I like to know|I prefer to know)", text, re.I):
            found.append(("preference", text))
    return found[:3]


def standalone(question, candidate):
    return candidate[0] == "name" and bool(declared_name(question)) or candidate[1] == " ".join(question.split())


def episode_excerpt(answer):
    # Remove link destinations (including signed URLs) and long Markdown table dividers.
    answer = re.sub(r"https?://[^\s)]+", "[link]", answer, flags=re.I)
    answer = re.sub(r"<br\s*/?>", " ", answer, flags=re.I)
    answer = re.sub(r"<[\w.-]+\.(?:ya?ml|json|txt)>", "[filename]", answer, flags=re.I)
    return re.sub(r"-{4,}", "---", answer)


def meaningful_exchange(question, answer, sources):
    return bool(sources and len(question.split()) >= 4 and len(answer) >= 80
                and not SKIP.search(question) and not SKIP.search(answer.replace(chr(96), ""))
                and not UNCERTAIN.search(answer))
