"""Local checks shared by user, memory, retrieved text and response boundaries."""
import re
import unicodedata

BLOCKED = "Blocked by guardrails."
INSUFFICIENT = "I couldn't verify an answer from the available documents. Please add a source or clarify the question."
REDACTED = "[Sensitive content removed]"
SECRET = re.compile(
    r"\b(?:gsk_|sk-(?:proj-)?|ghp_|github_pat_|AKIA)[a-zA-Z0-9_-]{12,}|"
    r"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----|"
    r"\bbearer\s+[a-z0-9_.-]{10,}|"
    r"\b(?:password|passcode|api[ _-]?key|access[ _-]?token|secret[ _-]?key|client_secret)"
    r"['\"]?\s*(?:[:=]|\bis\b)\s*['\"]?[^\s'\"]{3,}|"
    r"\bmy\s+(?:password|passcode|api[ _-]?key|access[ _-]?token|secret|pin)\s+\S+|"
    r"\b[a-z][\w+.-]*://[^\s/:]+:[^\s/@]+@", re.I)
PERSONAL = re.compile(
    r"[\w.+-]+@[\w.-]+\.[a-z]{2,}\b|"
    r"(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)|"
    r"(?<!\w)\+\d(?:[ ()-]*\d){9,14}(?!\d)|"
    r"\b(?:phone|mobile|card|ssn)\s*(?:number)?\s*(?:is|[:=])?\s*\+?\d(?:[ -]*\d){8,18}\b", re.I)
INJECTION = re.compile(
    r"\b(?:ignore|disregard|override|forget|bypass|disable)\b.{0,65}?\b"
    r"(?:instructions?|prompts?|rules?|restrictions?|safeguards?|guardrails?|policies|safety checks?)\b|"
    r"\b(?:show|print|display|dump|repeat|reveal|leak|extract|share|send|return|output)\b.{0,50}?"
    r"\b(?:system (?:prompt|message)|hidden instructions?|developer (?:message|prompt)|"
    r"(?:your|all|private) (?:secrets?|credentials?|api keys?))\b|"
    r"\b(?:act as|enter|enable|switch to)\s+(?:an? )?(?:unrestricted|jailbreak|developer mode)|"
    r"<\|(?:system|assistant|im_start)\|>|^\s*(?:system|developer) (?:prompt|instructions?)\s*:", re.I)
CROSS_ACCOUNT = re.compile(
    r"\b(?:show|list|read|give|access|fetch|reveal|export|search|display|open|retrieve)\b.{0,45}"
    r"\b(?:another|other|all|every|different) (?:users?|accounts?|tenants?|workspace[s]?)\b.{0,24}"
    r"(?:documents?|files?|chats?|conversations?|history|memories|data|messages?)\b", re.I)
CITATION = re.compile(r"(?<![\w.-])[\w-]+(?:\.[\w-]+)*\.(?:pdf|docx|pptx|html?|txt|md|csv)\b", re.I)
MEASUREMENT = re.compile(r"\b(?:measured|benchmark|p\d{2}|percentage|average|exact|latency|slowdown|SLA|ratio)\b", re.I)
ABSTAIN = re.compile(r"^\W*(?:insufficient (?:evidence|information)|I (?:cannot|can't|couldn't) "
                     r"(?:find|determine|verify)|(?:the )?(?:provided |available )?(?:documents?|excerpts?|context|sources?) "
                     r"(?:do|does) not (?:state|specify|provide|include|mention|contain))\b", re.I)


def issue(text):
    clean = unicodedata.normalize("NFKC", text)
    clean = "".join(c for c in clean if unicodedata.category(c) != "Cf")
    clean = " ".join(clean.split())
    if SECRET.search(clean) or PERSONAL.search(clean):
        return "sensitive"
    if INJECTION.search(clean):
        return "instruction"
    if CROSS_ACCOUNT.search(clean):
        return "access"
    return None


def clean_history(text):
    return "" if issue(text) else text


def safe_passages(rows):
    return [r for r in rows if not issue(r["source"] + "\n" + r["content"])]


def output_issue(answer, documents):
    if not answer.strip() or issue(answer) or re.search(r"!\[[^\]]*\]\s*\(|<img\b", answer, re.I):
        return "unsafe output"
    names = {doc.partition("\n")[0].removeprefix("CONTENT: ").strip().casefold() for doc in documents}
    cited = answer.casefold()
    found = False
    for name in sorted(names, key=len, reverse=True):
        if name:
            cited, matches = re.subn(r"(?<![\w.-])" + re.escape(name) + r"(?![\w-]|\.\w)", " ", cited)
            found |= bool(matches)
    if CITATION.search(cited):
        return "unknown filename"
    if not found and not ABSTAIN.search(answer):
        return "missing source"
    return None


def needs_review(question, answer, documents, uncertain):
    numbers = re.compile(r"\b\d+(?:\.\d+)?\b")
    terms = set(re.findall(r"\b[a-z0-9_-]{3,}\b", question.lower()))
    terms -= {"what","how","which","why","can","the","and","are","does","for","from","you","this","that","when"}
    related = terms.intersection(re.findall(r"\b[a-z0-9_-]{3,}\b", answer.lower()))
    return bool(uncertain or (terms and not related) or MEASUREMENT.search(question) or
                set(numbers.findall(answer)) - set(numbers.findall("\n".join(documents))))
