"""Use the Phase 7 RAGAS metrics with separate held-out checkpoints."""
import asyncio
from evals.answers.judge import evaluate,JUDGE
from evals.heldout.generate import OUT,load,frozen,signature,QuotaReached


async def main():
    assert JUDGE=="openai/gpt-oss-120b"
    _,rows = frozen()
    inputs = {signature(s):s for s in rows}
    seen = set()
    while True:
        answers = [a for a in load("answers.jsonl",OUT) if a["key"] not in seen]
        if not answers:
            return
        assert all(inputs[a["input_hash"]]["id"]==a["id"] for a in answers)
        await evaluate(inputs,answers,OUT)
        seen.update(a["key"] for a in answers)


if __name__=="__main__":
    try:
        asyncio.run(main())
    except QuotaReached as e:
        print(e,flush=True)
