"""Compare the baseline and hybrid router on labeled questions, without any chat data."""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
from time import perf_counter

os.environ.update(LOCAL_RAG="true", SEMANTIC_ROUTING="true", LOGFIRE_IGNORE_NO_CONFIG="1")
from app.agents import semantic_router as router, intent
from app.agents.name_memory import is_name_request
from app.services import automatic_memory, history_search
from app.tracing import usage

ROOT = Path(__file__).parent


def detailed(label, question):
    if label != "memory":
        return label
    req = history_search.parse(question)
    if req:
        return "previous" if req.scope == "previous_question" else "history"
    if automatic_memory.RECALL_EPISODE.search(question):
        return "episode"
    if is_name_request(question):
        return "name"
    if automatic_memory.ASK_PREFERENCES.fullmatch(question):
        return "preferences"
    return "profile"


def main():
    parser = argparse.ArgumentParser()
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--live", action="store_true", help="Run held-out questions with Groq fallback")
    modes.add_argument("--local", action="store_true", help="Run held-out questions without Groq classification")
    parser.add_argument("--retry-unavailable", action="store_true", help="Keep completed cases from this run")
    options = parser.parse_args()
    router.settings.GROQ_INTENT_FALLBACK = options.live
    if options.retry_unavailable and not options.live:
        parser.error("--retry-unavailable requires --live")
    cases = json.loads((ROOT/"golden.json").read_text())
    examples = set(sum(router.EXAMPLES.values(), ()))
    for labels in cases.values():
        assert not examples.intersection(sum(labels.values(), []))
    router.prototypes()
    rows = []
    for expected, questions in cases["dev"].items():
        for q in questions:
            if not intent.fixed(q):
                rows.append((expected, *router.scores(router.embed_query(q))))
    grid = []
    for threshold in [.75, .80, .85, .90]:
        for gap in [.0, .03, .06, .10]:
            selected = [(y, label) for y, label, score, margin in rows if score >= threshold and margin >= gap]
            grid.append(dict(min_score=threshold, min_margin=gap, accepted=len(selected),
                             errors=sum(y != label for y, label in selected)))
    print(grid)
    if not (options.live or options.local):
        return
    results = []
    prior = {}
    if options.retry_unavailable:
        previous = json.loads((ROOT/"results.json").read_text())
        if previous["score"] != router.MIN_SCORE or previous["margin"] != router.MIN_MARGIN:
            raise ValueError("Thresholds changed, start a new run")
        prior = {r["question"]: r for r in previous["test"]}
    for split, expected, questions in [(split, k, v) for split in ("test","audit","holdout")
                                        for k,v in cases[split].items()]:
        for question in questions:
            if question in prior and prior[question]["source"] != "unavailable":
                results.append(prior[question])
                continue
            baseline = detailed(intent.classify(question), question)
            stats = {"calls":0, "tokens":0}
            token = usage.set(stats)
            start = perf_counter()
            try:
                decision = router.route(question)
            finally:
                usage.reset(token)
            result = dict(split=split, question=question, expected=expected, baseline=baseline,
                          actual=detailed(decision.label, question), source=decision.source,
                          score=round(decision.score,4), margin=round(decision.margin,4),
                          ms=round((perf_counter()-start)*1000,2), **stats)
            if question in prior:
                result["retry"] = True
            results.append(result)
            if result["actual"] != expected:
                print(result)
    summary = dict(total=len(results), baseline=sum(r["expected"]==r["baseline"] for r in results),
                   hybrid=sum(r["expected"]==r["actual"] for r in results),
                   sources=Counter(r["source"] for r in results),
                   calls=sum(r["calls"] for r in results), tokens=sum(r["tokens"] for r in results))
    print(summary)
    if options.local:
        assert not summary["calls"] and not summary["tokens"]
    path = ROOT / ("local-results.json" if options.local else "results.json")
    path.write_text(json.dumps(dict(summary=summary, grid=grid,
        dev_scored=len(rows), score=router.MIN_SCORE, margin=router.MIN_MARGIN, test=results), indent=2))


if __name__ == "__main__":
    main()
