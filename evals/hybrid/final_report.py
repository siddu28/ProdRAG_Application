"""Aggregate matched cases and ID-based RAGAS on final packed contexts."""
import asyncio
import csv
from statistics import mean

from evals.hybrid.final_answers import cases, key, METHODS, ARCHIVE, load, OUT, json
from evals.baseline.score import distribution
from ragas import SingleTurnSample
from ragas.metrics._context_precision import IDBasedContextPrecision
from ragas.metrics._context_recall import IDBasedContextRecall


async def main():
    precision, recall = IDBasedContextPrecision(), IDBasedContextRecall()
    rows = json.loads((OUT/"retrieved.json").read_bytes())
    answers = {r["key"]:r for folder in (ARCHIVE,OUT) for r in load("answers.jsonl",folder)}
    scores = {(r["key"],r["metric"]):r["value"] for folder in (ARCHIVE,OUT)
              for r in load("scores.jsonl",folder) if r["judge"]=="openai/gpt-oss-120b"}
    prompt_keys = {(m,s["id"]):key(s) for m,s in cases()}
    names = ("faithfulness","correctness","context_recall","relevancy")
    matched = [r["id"] for r in rows if r["answerable"] and
               all((prompt_keys.get((m,r["id"])),k) in scores for m in METHODS for k in names)]
    results, details = {}, []
    for method in METHODS:
        for r in rows:
            v = r[method]
            entry = dict(id=r["id"],method=method,answerable=r["answerable"],disagree=r["disagree"],
                         ms=v["ms"],tokens=v["tokens"])
            if r["answerable"]:
                case = SingleTurnSample(retrieved_context_ids=list(map(str,v["visible"])),
                                        reference_context_ids=list(map(str,r["refs"])))
                hits = len(set(v["visible"]) & set(r["refs"]))
                entry.update({k:v[k] for k in ("recall5","recall","precision","hit","mrr","ndcg","coverage","complete")})
                entry["id_precision"] = await precision.single_turn_ascore(case)
                entry["id_recall"] = await recall.single_turn_ascore(case)
                assert abs(entry["id_precision"]-hits/len(v["visible"]))<1e-6
                assert abs(entry["id_recall"]-hits/len(r["refs"]))<1e-6
            k = prompt_keys.get((method,r["id"]))
            if k in answers:
                a = answers[k]
                entry.update(generation_ms=a["ms"],total_ms=a["ms"]+v["ms"],
                             input_tokens=a["input_tokens"],output_tokens=a["output_tokens"])
                entry.update({metric:scores[k,metric] for metric in names if (k,metric) in scores})
            details.append(entry)
        sample = [r for r in details if r["method"]==method]
        result = {k:round(mean(r[k] for r in sample if r["answerable"]),6)
                  for k in ("recall5","recall","precision","hit","mrr","ndcg","coverage","complete","id_precision","id_recall")}
        result["retrieval_ms"] = distribution([r["ms"] for r in sample])
        judged = [r for r in sample if r["id"] in matched]
        generated = [r for r in sample if "generation_ms" in r]
        result["answers"] = len(generated)
        if generated:
            result["usage"] = {k:round(mean(r[k] for r in generated),2) for k in
                               ("input_tokens","output_tokens","generation_ms","total_ms")}
        if judged:
            result["ragas"] = {k:round(mean(r[k] for r in judged),6) for k in names}
        results[method] = result
    summary = dict(questions=len(rows),answerable=sum(r["answerable"] for r in rows),
                   reranked=sum(r["disagree"] for r in rows), matched_ids=matched, results=results)
    for filename in ("answers","judge_calls"):
        calls = load(filename+".jsonl",OUT)
        summary[filename] = dict(new=len(calls),tokens=sum(a["input_tokens"]+a["output_tokens"] for a in calls))
    (OUT/"summary.json").write_text(json.dumps(summary,indent=2)+"\n")
    with (OUT/"metrics.csv").open("w",newline="") as f:
        writer=csv.DictWriter(f,fieldnames=list(dict.fromkeys(k for r in details for k in r)),lineterminator="\n")
        writer.writeheader()
        writer.writerows(details)
    print(summary)


if __name__ == "__main__":
    asyncio.run(main())

