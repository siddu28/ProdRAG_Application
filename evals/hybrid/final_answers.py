"""Generate and judge only unique frozen prompts in the fixed Phase 6 sample."""
import asyncio
from copy import deepcopy
import json
import logging
import sys

from evals.hybrid.final import ARCHIVE, OUT, SUBSET, dataset, settings, DEV
from evals.answers.generate import load, signature, request, connection, append, QuotaReached

METHODS = ("dense","hybrid","selective")


def cases():
    prior = {s["id"]:s for s in json.loads((ARCHIVE/"inputs.json").read_bytes())}
    _, corpus, _ = dataset()
    rows = json.loads((OUT/"retrieved.json").read_bytes())
    assert len(rows)==30
    test = {s["id"]:s for s in map(json.loads,(DEV.parent/"test.jsonl").read_bytes().splitlines())}
    for row in rows:
        i = row["id"]
        base = prior[i]
        assert test[i]["question"] == base["question"] and test[i]["reference"]==base["reference"]
        for method in METHODS:
            result = row[method]
            docs = []
            for key,end in result["ends"].items():
                chunk = corpus[int(key)]
                docs.append("CONTENT: "+chunk["source"]+"\n"+chunk["text"][:end-chunk["start"]])
            if method=="dense":
                assert base["contexts"] == docs, i
            s = deepcopy(base)
            old = "\n\n".join(base["contexts"])
            msg = s["messages"][1]
            assert msg["content"].count(old)==1
            msg["content"] = msg["content"].replace(old,"\n\n".join(docs))
            s.update(contexts=docs, retrieval_ms=result["ms"], bge_tokens=result["tokens"])
            if i in SUBSET:
                yield method, s


def args(s):
    return dict(model="openai/gpt-oss-20b",messages=s["messages"],temperature=0,reasoning_effort="low")


def key(s):
    return signature([s["id"],s["label"],args(s)])


def generate(candidates):
    saved = {r["key"]:r for folder in (ARCHIVE,OUT) for r in load("answers.jsonl",folder)}
    client = connection()
    for method,s in candidates:
        k = key(s)
        if k in saved:
            continue
        assert method!="dense"
        response,stats = request(client,**args(s))
        answer = dict(id=s["id"],label=s["label"],key=k,input_hash=signature(s),answer=response,**stats)
        append("answers.jsonl",answer,OUT)
        saved[k]=answer
        print("Generated",method,s["id"],stats["remaining_requests"],flush=True)


def main():
    logging.getLogger("httpx").setLevel(logging.WARNING)
    candidates = list(cases())
    assert len(candidates)==27
    if "--judge" not in sys.argv:
        generate(candidates)
    else:
        from evals.answers.judge import evaluate, JUDGE
        assert JUDGE=="openai/gpt-oss-120b"
        inputs = {signature(s):s for _,s in candidates}
        answers = load("answers.jsonl",OUT)
        assert all(a["input_hash"] in inputs and key(inputs[a["input_hash"]])==a["key"] for a in answers)
        asyncio.run(evaluate(inputs,answers,OUT))


if __name__ == "__main__":
    try:
        main()
    except QuotaReached as e:
        print(e,flush=True)

