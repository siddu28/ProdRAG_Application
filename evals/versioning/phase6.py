"""Run with python -m evals.versioning.phase6 --live. Uses Groq for synthetic examples only."""
import argparse
from collections import Counter
from contextlib import chdir
from datetime import UTC, date, datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import statistics
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch
from uuid import uuid4

os.environ["LOCAL_RAG"] = "true"
os.environ["LOGFIRE_IGNORE_NO_CONFIG"] = "1"
import psycopg
from qdrant_client import QdrantClient, models
from langgraph.checkpoint.memory import InMemorySaver
from app.config import settings
from app.guardrails import frameworks
from app.ingestion import processor, versioning
from app.ingestion.publication import publish
from app.ingestion.uploads import workspace_key, set_authority, set_validity, Validity
from app.main import run_turn, QueryRequest, workflow
from app.services import database, freshness, chat_memory, answer_cache
from app.services.retrieval import temporal, qdrant_service, hybrid, conflicts
from app.services.retrieval.embedding import get_embedding_model
from app.services.retrieval.token_budget import tokenizer
from app.agents.nodes.responder import local_llm
from app.tracing import usage

ROOT = Path(__file__).resolve().parent
QUESTION = "How many days of annual leave are employees entitled to?"
CLAIM = "Employees are entitled to take {} days of annual leave."
# Expected contradiction labels are fixed independently of the detector.
PAIRS = [
    ("annual leave", CLAIM.format(15), CLAIM.format(25), True),
    ("annual leave", CLAIM.format(25), CLAIM.format(25), False),
    ("annual leave", CLAIM.format(15), "Employees receive 25 days of annual leave.", True),
    ("annual leave", "Contractors receive 10 days of annual leave.", "Employees receive 25 days of annual leave.", False),
    ("session timeout", "The session timeout is 10 minutes.", "The session timeout is 20 minutes.", True),
    ("session timeout", "The session timeout is 60 minutes.", "The session timeout is 1 hour.", False),
    ("remote access", "Remote access is allowed.", "Remote access is prohibited.", True),
    ("remote access", "Remote access is permitted for staff.", "Remote access is prohibited for guests.", False),
    ("backup schedule", "The backup schedule runs only on Monday.", "The backup schedule runs only on Friday.", True),
    ("backup schedule", "The backup schedule runs on Friday.", "The backup schedule includes Friday.", False),
    ("file upload", "The file upload limit is 10 MB.", "The file upload limit is 20 MB.", True),
    ("file upload", "The file upload limit is 10 MB.", "The file upload limit is 10 MB per file.", False),
]
report = dict(checks=[], turns=[], pairs=[], timings_ms={})


def check(category, case, expected, observed):
    row = dict(category=category, case=case, expected=expected, observed=observed, passed=expected == observed)
    report["checks"].append(row)
    print(case, observed, flush=True)


def measure(name, operation):
    times = []
    for _ in range(21):
        start = perf_counter()
        operation()
        times.append((perf_counter() - start) * 1000)
    report["timings_ms"][name] = dict(median=round(statistics.median(times), 4),
                                       p95=round(sorted(times)[19], 4), n=len(times))


def compare():
    meta = {k: dict(document=k, authority=None, shared=False) for k in ("a", "b")}
    for topic, a, b, label in PAIRS:
        docs = ["CONTENT: A.txt\n" + a, "CONTENT: B.txt\n" + b]
        stats = dict(calls=0, tokens=0)
        token = usage.set(stats)
        start = perf_counter()
        try:
            result = conflicts.check(local_llm, topic, docs, ["a", "b"], meta, print)
        finally:
            usage.reset(token)
        outcome = result[0] if result else "none"
        report["pairs"].append(dict(topic=topic, left=a, right=b, expected=label, decision=outcome,
                                    ms=round(1000*(perf_counter()-start), 2), **stats))
        print(topic, outcome, stats, flush=True)
    counts = Counter(("T" if (r["decision"] == "unresolved") == r["expected"] else "F")
                     + ("P" if r["decision"] == "unresolved" else "N") for r in report["pairs"])
    report["confusion"] = dict(counts)


def exercise(db, owner, other):
    thread = uuid4()
    for i, user in enumerate([owner, other]):
        db.execute("INSERT INTO users(id,username,password_hash) VALUES(%s,%s,'fixture')", (user, f"test{i}"))
    db.execute("INSERT INTO conversations(id,user_id) VALUES(%s,%s)", (thread, owner))
    agent = workflow.compile(checkpointer=InMemorySaver())
    year = datetime.now(UTC).year
    first, second = date(year-2, 1, 1), date(year-1, 1, 1)
    future = date(year+1, 1, 1)

    def upload(name, body, user=owner, choice=None):
        path = Path(name)
        path.write_text(body, encoding="utf8")
        return versioning.classify_upload(db, user, name, sha256(path.read_bytes()).hexdigest(),
                                          path, workspace_key(user), choice)

    def vid(name):
        return db.execute("SELECT version_id FROM document_versions WHERE raw_key LIKE %s",
                          ("%/" + name,)).fetchone()["version_id"]

    def dates(version, start, end=None, user=owner):
        set_validity(db, user, version, Validity(effective_from=start, effective_until=end))

    def search(case, expected, q=QUESTION, user=owner):
        labels, groups = temporal.plan(db, user, q)
        names = []
        for group in groups or [{}]:
            hits = qdrant_service.search_enterprise_knowledge(q, workspace=workspace_key(user), versions=list(group))
            names.extend(h["source"] for h in hits)
        check("current" if labels == ["current"] else "history", case, sorted(expected), sorted(names))

    written = {}

    def ask(case, expected, forbidden, q=QUESTION, status=None):
        request = QueryRequest(q=q, thread_id=str(thread))
        result = run_turn(request, lambda event: None, owner, agent, "fixed", db)
        pending = result.pop("_cache_write", None)
        if pending:
            written[case] = pending[0]
            answer_cache.save(*pending)
        if result["status"] != "error":
            database.record(db, thread, q, result)
        answer = result["answer"]
        plain = answer.replace("**", "")
        passed = (all(term in plain for term in expected) and not any(term in plain for term in forbidden)
                  and (not status or status == result["status"]))
        row = dict(case=case, question=q, expected=expected, forbidden=forbidden, expected_status=status,
                   passed=passed, answer=answer, sources=[s.splitlines()[0] for s in result["sources"]],
                   **{key: result.get(key) for key in ("status","cache","calls","tokens","seconds","conflict")})
        report["turns"].append(row)
        print(case, json.dumps(row), flush=True)
        return result

    old, new, guide = "Leave_v1.txt", "Leave_v2.txt", "Handbook.txt"
    check("upload", "baseline", "new", upload(old, CLAIM.format(15))["action"])
    v1 = vid(old)
    dates(v1, first)
    check("upload", "binary", "binary", upload("Copy.txt", CLAIM.format(15))["match"])
    check("upload", "whitespace", "normalized", upload("Spacing.txt", CLAIM.format(15).replace("take ", "take   "))["match"])
    search("baseline", [old])
    oldstamp, _ = freshness.snapshot(db, owner)
    ask("baseline", ["15 days", old], ["25 days"])
    cached = "baseline" in written
    check("cache", "baseline cache write requested", True, cached)

    def neighbor(stamp):
        # Probe the actual Redis vector partition, holding every other key dimension fixed.
        import numpy as np
        vector = np.asarray(answer_cache.embed_query(QUESTION), dtype=np.float32).tobytes()
        user_id, chat, revision = written["baseline"]
        if not revision.endswith("." + oldstamp):
            raise RuntimeError("Cache partition missing document fingerprint")
        scope = (user_id, chat, revision.removesuffix(oldstamp) + stamp)
        return answer_cache.nearest(scope, vector)[0] > 0
    if cached:
        check("cache", "nearest before publication", True, neighbor(oldstamp))
    check("upload", "pending", True, upload(new, CLAIM.format(25))["staged"])
    v2 = vid(new)
    search("stage hidden", [old])
    check("cache", "stable through staging", True, oldstamp == freshness.snapshot(db, owner)[0])
    ask("warm cache", ["15 days", old], ["25 days"], status="Served from cache.")
    dates(v2, future)
    publish(db, owner, v2, v1)
    search("scheduled predecessor", [old])
    search("future date", [new], f"Annual leave as of {future.isoformat()}")
    dates(v2, second)
    search("published", [new])
    search("historical date", [old], f"Annual leave as of {year-2}-06-01")
    search("inclusive boundary", [new], f"Annual leave as of {second.isoformat()}")
    search("previous", [old], "What was the previous leave policy?")
    search("explicit comparison", [old, new], "Compare leave policy v1 and v2")
    stamp, meta = freshness.snapshot(db, owner)
    check("cache", "publication changes snapshot", True, stamp != oldstamp)
    if cached:
        check("cache", "old neighbor excluded", False, neighbor(stamp))
    check("memory", "chat filtered", False, "15 days" in chat_memory.rolling_history(db, thread, stamp))
    episode = dict(kind="episode", id=uuid4(), body="Annual leave was 15 days", source_snapshot=oldstamp)
    chat_memory.index_episode(owner, episode["id"], episode["body"])
    check("memory", "vector control", [episode["body"]], chat_memory.context([episode], owner, episode["body"])[1])
    check("memory", "stale vector excluded", [], chat_memory.context(
        freshness.current_items([episode], stamp), owner, episode["body"])[1])
    personal = dict(kind="preference", body="Keep it short")
    check("memory", "episode eligible before change", [episode], freshness.current_items([episode], oldstamp))
    check("memory", "only preference remains", [personal], freshness.current_items([personal, episode], stamp))
    check("memory", "explicit warning", True, freshness.historical_items([episode], stamp)[0]["body"].startswith("Historical"))
    result = ask("after publication", ["25 days", new], ["15 days"])
    check("cache", "old entry missed", True, not result.get("cache") and new in result["answer"])
    dates(v2, second, future)
    check("cache", "date correction partitions cache", True, freshness.snapshot(db, owner)[0] != stamp)
    dates(v2, second)
    ask("historical", ["15 days", old], ["25 days"], f"How many days of annual leave were employees entitled to in {year-2}?")
    publish(db, owner, v1, v2)
    search("restore", [old])
    answer_cache.invalidate(owner)
    if cached:
        check("cache", "owner eviction removes original vector", False, neighbor(oldstamp))
    ask("after restore", ["15 days", old], ["25 days"])
    publish(db, owner, v2, v1)
    search("republish", [new])
    upload("Private.txt", CLAIM.format(42), other)
    private = vid("Private.txt")
    dates(private, first, second, other)
    search("expired only", [], user=other)
    search("before expiry", ["Private.txt"], f"Annual leave in {year-2}", other)
    search("exclusive expiry", [], f"Annual leave as of {second.isoformat()}", other)
    dates(private, first, None, other)
    search("other owner", ["Private.txt"], user=other)
    search("no private leak", [new])
    upload(guide, CLAIM.format(30), choice="separate")
    search("two independent policies", [new, guide])
    ask("unresolved", ["25 days", "30 days", new, guide], [], status="Source conflict")
    before = freshness.snapshot(db, owner)[0]
    set_authority(db, owner, vid(guide), "primary")
    check("cache", "priority partitions cache", True, before != freshness.snapshot(db, owner)[0])
    ask("primary", ["30 days", guide], ["25 days"], status="Primary source")
    set_authority(db, owner, v2, "primary")
    ask("tied", ["25 days", "30 days"], [], status="Source conflict")
    _, groups = temporal.plan(db, owner, QUESTION)
    _, meta = freshness.snapshot(db, owner, groups)
    ids = [str(v2), str(vid(guide))]
    docs = [f"CONTENT: {name}\n{CLAIM.format(n)}" for name,n in [(new,25),(guide,30)]]
    measure("date_plan", lambda: temporal.plan(db, owner, QUESTION))
    measure("snapshot", lambda: freshness.snapshot(db, owner, groups))
    measure("exact_pair", lambda: conflicts.check(None, QUESTION, docs, ids, meta, print))
    compare()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true", required=True, help="Allow synthetic Groq requests")
    parser.parse_args()
    if not (settings.TOKEN_INDEX and settings.HYBRID and settings.CACHE_ENABLED):
        raise SystemExit("Requires bge256_v1, hybrid and Redis cache")
    report.update(started=datetime.now(UTC).isoformat(), profile=settings.PROFILE, model=settings.LOCAL_GROQ_MODEL,
                  rerank=settings.RERANK_MODE)
    owner, other = uuid4(), uuid4()
    get_embedding_model()
    tokenizer()
    hybrid.encoder()
    answer_cache.client.ping()
    frameworks.startup()
    memory = QdrantClient(":memory:")
    try:
        dense = models.VectorParams(size=384, distance=models.Distance.COSINE)
        memory.create_collection(settings.DENSE_COLLECTION, vectors_config=dense)
        memory.create_collection(settings.HYBRID_COLLECTION, vectors_config={"dense":dense},
            sparse_vectors_config={"bm25": models.SparseVectorParams(modifier=models.Modifier.IDF)})
        with psycopg.connect(**database.pool.kwargs) as db, db.transaction(force_rollback=True):
            schema = "eval_versions_" + uuid4().hex
            db.execute(f"CREATE SCHEMA {schema}")
            db.execute(f"SET LOCAL search_path TO {schema}")
            db.execute(database.SCHEMA, prepare=False)
            db.execute(Path("app/ingestion/document_catalog.sql").read_text(), prepare=False)
            with (TemporaryDirectory() as tmp, chdir(tmp), patch.object(processor,"qdrant_client",memory),
                  patch.object(qdrant_service,"client",memory), patch.object(chat_memory,"client",memory)):
                exercise(db, owner, other)
        report["complete"] = True
    finally:
        (ROOT / "results.json").write_text(json.dumps(report, indent=2, default=str), encoding="utf8")
        memory.close()
        frameworks.shutdown()
        answer_cache.invalidate(owner)
    if any(not r["passed"] for r in report["checks"] + report["turns"]):
        raise SystemExit("A lifecycle assertion failed. Review results.json.")


if __name__ == "__main__":
    main()
