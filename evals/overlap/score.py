"""Compare target overlap, actual overlap, and repeated text in returned contexts."""
from collections import defaultdict
import json
from statistics import mean

from evals.development.score import raw, analyze, export
from evals.overlap.run import CONFIGS, key, make, OUT, PRIOR

SIZES = tuple(key(s,o) for s,o in CONFIGS)
REFERENCES = ("256/32","448/56")


def repeated_fraction(chunks):
    """Fraction of returned source character positions repeated, within document."""
    ranges = defaultdict(list)
    total = unique = 0
    for c in chunks:
        ranges[c["document"]].append((c["start"], c["end"]))
        total += c["end"]-c["start"]
    for spans in ranges.values():
        stop = 0
        for a,b in sorted(spans):
            unique += max(0, b-max(stop,a))
            stop = max(stop,b)
    return (total-unique)/total


def evaluate():
    runs = json.loads((OUT/"run.json").read_bytes())["runs"]
    prior = json.loads((PRIOR/"run.json").read_bytes())["runs"]
    assert set(runs)==set(SIZES)
    def build(label,tok,data):
        s,o = map(int,label.split("/"))
        corpus,stats = make(s,tok,data,o)
        run = runs[label]
        assert all(run[k]==v for k,v in stats.items())
        if o==s//8:
            assert run["queries"]==prior[str(s)]["queries"]
        return corpus,stats

    records = raw(OUT,SIZES,build,pilot_runs=None)
    questions, _, candidates = records
    selected = defaultdict(list)
    for c in candidates:
        if c["reranked_rank"]<=5:
            selected[c["size"],c["id"]].append(c)
    for q in questions:
        chunks = selected[q["size"],q["id"]]
        assert len(chunks)==5
        q["repeated_fraction"] = repeated_fraction(chunks)
    results = analyze(records,SIZES,REFERENCES)
    for r in results["comparison"]:
        label = r["size"]
        run = runs[label]
        size, target = map(int,label.split("/"))
        group = r["group"]
        rows = [q for q in questions if q["size"]==label and
                (group=="development70" or q["pilot"]==(group=="pilot20"))]
        r.update(chunk_tokens=size, target_overlap=target, actual_overlap=run["mean_overlap"],
                 chunks=run["chunks"], origin=run["origin"],
                 repeated_fraction=mean(x["repeated_fraction"] for x in rows))
    export(results,OUT)


if __name__=="__main__":
    evaluate()
