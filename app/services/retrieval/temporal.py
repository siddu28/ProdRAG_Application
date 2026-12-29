"""Resolve publication history and validity before either retrieval branch runs."""
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import re

from app.config import settings

DATE = re.compile(r"(?<![\w.-])(?:19|20)\d{2}(?:-\d{1,2}-\d{1,2})?\b")
PREVIOUS = re.compile(r"\b(?:previous|earlier|prior|old|older|last)\s+(?:\w+\s+){0,3}"
                      r"(?:versions?|polic(?:y|ies)|revisions?|editions?|rules?|documents?)\b"
                      r"|\bbefore (?:the )?(?:latest|last|current|most recent) (?:update|change|revision|version)\b")
COMPARE = re.compile(r"\b(?:compar\w*|differ\w*|changes?|changed|versus|vs|between|contrast)\b")
BAD_DATE = "Please specify a year or a calendar date in YYYY-MM-DD format."
MISSING = ("I couldn't find a published version covering the requested period. "
           "Check the effective dates in Documents or specify another date.")


@dataclass(frozen=True)
class Period:
    document: str
    version: str
    number: int
    start: datetime
    end: datetime | None

    def contains(self, at):
        return self.start <= at and (self.end is None or at < self.end)


def timeline(db, user, profile):
    rows = db.execute("""SELECT c.document_id,v.version_id,v.version_number,v.effective_from,
                 v.effective_until,p.activated_at
        FROM document_catalog c JOIN document_versions v USING(document_id)
        JOIN document_publications p USING(version_id)
        WHERE (c.owner_id IS NULL OR c.owner_id=%s) AND v.profile=%s AND NOT v.staged
          AND v.status IN ('active','superseded','expired')
        ORDER BY c.document_id,p.event_id""", (user, profile))
    return periods(rows)


def periods(rows):
    events = defaultdict(list)
    seen = set()
    for row in rows:
        doc, vid = str(row["document_id"]), str(row["version_id"])
        start = row["effective_from"] or row["activated_at"]
        if vid in seen:  # A restore must not rewrite the original publication interval.
            start = max(start, row["activated_at"])
        seen.add(vid)
        events[doc].append((vid, row["version_number"], start, row["effective_until"]))
    result = []
    for doc, history in events.items():
        cutoff = None
        for vid, number, start, end in reversed(history):
            if cutoff is not None:
                end = min(end, cutoff) if end else cutoff
            if end is None or start < end:
                result.append(Period(doc, vid, number, start, end))
                # An empty interval (e.g. an already expired restore after a date
                # correction) never took effect, so it cannot retire its predecessor.
                cutoff = start
    return result


def intent(question, now):
    q = " ".join(question.casefold().split())
    compare = bool(COMPARE.search(q))
    previous = bool(PREVIOUS.search(q))
    dates = DATE.findall(q)
    if re.search(r"\b(?:as of|on|in|during|before|after|from)\s+\d{1,4}/\d", q):
        raise ValueError(BAD_DATE)
    if re.search(r"(?<![\w.-])(?:19|20)\d{2}-\d", q) and not any("-" in d for d in dates):
        raise ValueError(BAD_DATE)
    if re.search(r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+(?:\d{1,2},?\s+)?(?:19|20)\d{2}\b", q):
        raise ValueError(BAD_DATE)
    if re.search(r"\b(?:last|next|previous) year\b|\b(?:yesterday|tomorrow)\b", q):
        if dates:
            raise ValueError("Please give both dates explicitly.")
        if "yesterday" in q or "tomorrow" in q:
            dates = [(now + timedelta(days=1 if "tomorrow" in q else -1)).date().isoformat()]
        else:
            dates = [str(now.year + (1 if "next year" in q else -1))]
    if dates and (compare or any("-" in d for d in dates) or re.search(
            r"\b(?:as of|as at|in|during|for|on|about|from|before|after|since|until)\s+(?:19|20)\d{2}\b"
            r"|\b(?:policy|policies|year)\b", q)):
        if len(dates) > 2 or (len(dates) == 2 and not compare):
            raise ValueError("Please ask about one date or compare two dates.")
        if re.search(r"\b(?:before|after|since|until)\s+(?:19|20)\d\d", q):
            raise ValueError("Please give a specific as-of date or compare two dates.")
        if len(dates) == 1 and compare and re.search(r"\b(?:current|today|now|latest)\b", q):
            dates.append("current")
        return dates
    versions = re.findall(r"\b(?:v|version\s+)(\d{1,5})\b(?!\.\d)", q)
    if versions and re.search(r"\b(?:policy|policies|document|revision|handbook|uploaded)\b", q):
        if len(versions) > 2:
            raise ValueError("Please compare at most two document versions.")
        labels = [f"v{int(n)}" for n in versions]
        if compare and len(labels) == 1 and re.search(r"\b(?:current|latest)\b", q):
            labels.append("current")
        return labels
    if re.search(r"\b(?:last|previous|next) (?:month|week|quarter)\b", q):
        raise ValueError(BAD_DATE)
    if previous or re.search(r"\bwhat (?:has )?changed (?:in|since|between)\b", q):
        return ["previous", "current"] if compare or re.search(r"\band (?:the )?(?:current|latest)\b", q) else ["previous"]
    if "as of" in q and "today" not in q and "now" not in q:
        raise ValueError(BAD_DATE)
    return ["current"]


def select(periods, label, now):
    if label.startswith("v"):
        return [p for p in periods if p.number == int(label[1:])]
    if label == "current":
        return [p for p in periods if p.contains(now)]
    if label == "previous":
        previous = {}
        for p in periods:
            if p.end and p.end <= now and (p.document not in previous or p.end > previous[p.document].end):
                previous[p.document] = p
        return list(previous.values())
    if len(label) == 4:
        start = datetime(int(label), 1, 1, tzinfo=UTC)
        end = start.replace(year=start.year+1)
        return [p for p in periods if p.start < end and (p.end is None or p.end > start)]
    try:
        at = datetime.strptime(label, "%Y-%m-%d").replace(tzinfo=UTC)
    except ValueError:
        raise ValueError(BAD_DATE) from None
    return [p for p in periods if p.start < at + timedelta(days=1) and (p.end is None or at < p.end)]


def resolve(periods, question, now):
    labels = intent(question, now)
    sides = [select(periods, label, now) for label in labels]
    if len(sides) == 2:
        common = {p.document for p in sides[0]} & {p.document for p in sides[1]}
        sides = [[p for p in side if p.document in common] for side in sides]
    groups = []
    for label, side in zip(labels, sides):
        if not side:
            return labels, []
        # Search each period's revisions separately so one cannot crowd out the others.
        buckets = defaultdict(dict)
        positions = defaultdict(int)
        for p in side:
            i = positions[p.document]
            positions[p.document] += 1
            start = p.start.astimezone(UTC).isoformat(timespec="seconds")
            end = p.end.astimezone(UTC).isoformat(timespec="seconds") if p.end else "open"
            buckets[i][p.version] = f"{label} | v{p.number} | {start} to {end} (exclusive)"
        groups.extend(buckets.values())
    if len(groups) > 4:
        raise ValueError("Several revisions cover that period. Please narrow the question to a specific date.")
    return labels, groups


def plan(db, user, question):
    return resolve(timeline(db, user, settings.PROFILE), question, datetime.now(UTC))
