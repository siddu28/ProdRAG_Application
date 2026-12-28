"""Send frozen responder prompts to Groq, checkpointing successful answers."""
import json
import hashlib
from pathlib import Path
import sys
from time import perf_counter,sleep
from openai import RateLimitError
from evals.answers.check import connection, settings

OUT = Path(__file__).resolve().parent/"results"


class QuotaReached(RuntimeError):
    pass


def signature(data):
    return hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()


def append(name,row,directory=OUT):
    with (directory/name).open("a",encoding="utf8") as f:
        f.write(json.dumps(row,ensure_ascii=False)+"\n")


def load(name,directory=OUT):
    path = directory/name
    return [json.loads(line) for line in path.read_bytes().splitlines()] if path.exists() else []


def request(client,**kwargs):
    for attempt in range(4):
        start = perf_counter()
        try:
            raw = client.chat.completions.with_raw_response.create(**kwargs)
        except RateLimitError as e:
            delay = float(e.response.headers.get("retry-after","60"))
            if delay>90 or attempt==3:
                raise QuotaReached(f"Rate limited. Retry after {delay} seconds.") from None
            print("Cooling down",delay,"seconds",flush=True)
            sleep(delay+2)
            continue
        response = raw.parse()
        usage = response.usage
        stats = dict(model=response.model,input_tokens=usage.prompt_tokens,output_tokens=usage.completion_tokens,
                     ms=round((perf_counter()-start)*1000,2),
                     remaining_requests=raw.headers.get("x-ratelimit-remaining-requests"),
                     reset_requests=raw.headers.get("x-ratelimit-reset-requests"))
        text = response.choices[0].message.content
        if not text or response.choices[0].finish_reason!="stop":
            raise RuntimeError("Incomplete output, no score recorded")
        return text,stats


def main(full=False):
    from evals.answers.reduced import select
    client = connection()
    done = {r["key"] for r in load("answers.jsonl")}
    rows = json.loads((OUT/"inputs.json").read_bytes())
    for s in (rows if full else select(rows)):
        args = dict(model=settings.LOCAL_GROQ_MODEL,messages=s["messages"],temperature=0,
                    reasoning_effort="low")
        key = signature([s["id"],s["label"],args])
        if key in done:
            continue
        answer,stats = request(client,**args)
        append("answers.jsonl",dict(id=s["id"],label=s["label"],key=key,input_hash=signature(s),
                                    answer=answer,**stats))
        print(s["id"],s["label"],stats,flush=True)
        if stats["remaining_requests"]=="0":
            print("Responder quota reached. Progress saved.",flush=True)
            break


if __name__=="__main__":
    try:
        main("--full" in sys.argv)
    except QuotaReached as e:
        print(e,flush=True)
