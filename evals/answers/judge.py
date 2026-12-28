"""Run RAGAS on full packed contexts, caching each validated judge response."""
import os
os.environ.update(RAGAS_DO_NOT_TRACK="true",LOCAL_RAG="true",LOGFIRE_IGNORE_NO_CONFIG="1")
import asyncio
import json
import math
import sys
from openai.lib._pydantic import to_strict_json_schema
from ragas.llms.base import InstructorBaseRagasLLM
from ragas.embeddings.base import BaseRagasEmbedding
from ragas.metrics.collections import (AnswerCorrectness, AnswerRelevancy, ContextPrecision,
                                        ContextRecall, Faithfulness)
from app.services.retrieval.embedding import embed_texts
from evals.answers.check import connection,JUDGE
from evals.answers.generate import OUT,load,append,signature,request,QuotaReached


class LocalBGE(BaseRagasEmbedding):
    def embed_text(self,text,**kwargs):
        return embed_texts([text])[0]

    async def aembed_text(self,text,**kwargs):
        return self.embed_text(text)


class Judge(InstructorBaseRagasLLM):
    def __init__(self,directory=OUT):
        self.directory = directory
        self.client = connection(True)
        self.exhausted = False
        self.cache = {r["key"]:r["result"] for r in load("judge_calls.jsonl",directory)}

    def generate(self,prompt,response_model):
        args = dict(model=JUDGE,temperature=0,reasoning_effort="low",
                    messages=[dict(role="user",content=prompt)],
                    response_format=dict(type="json_schema",json_schema=dict(
                        name=response_model.__name__,strict=True,schema=to_strict_json_schema(response_model))))
        key = signature(args)
        if key not in self.cache:
            if self.exhausted:
                raise QuotaReached("Judge quota reached. Progress saved.")
            text,stats = request(self.client,**args)
            self.exhausted = stats["remaining_requests"]=="0"
            result = response_model.model_validate_json(text).model_dump(mode="json")
            append("judge_calls.jsonl",dict(key=key,result=result,**stats),self.directory)
            self.cache[key] = result
            print(response_model.__name__,stats["remaining_requests"],flush=True)
        return response_model.model_validate(self.cache[key])

    async def agenerate(self,prompt,response_model):
        return self.generate(prompt,response_model)


async def main():
    from evals.answers.reduced import active_answers,select
    rows = json.loads((OUT/"inputs.json").read_bytes())
    inputs = {signature(s):s for s in (rows if "--full" in sys.argv else select(rows))}
    answers = active_answers(inputs,load("answers.jsonl"))
    await evaluate(inputs,answers,OUT)


async def evaluate(inputs,answers,directory):
    done = {(r["key"],r["metric"],r["judge"]) for r in load("scores.jsonl",directory)}
    judge,emb = Judge(directory),LocalBGE()
    metrics = [
        ("faithfulness",Faithfulness(llm=judge),("user_input","response","retrieved_contexts")),
        ("correctness",AnswerCorrectness(llm=judge,embeddings=emb),("user_input","response","reference")),
        ("context_recall",ContextRecall(llm=judge),("user_input","reference","retrieved_contexts")),
        ("relevancy",AnswerRelevancy(llm=judge,embeddings=emb,strictness=1),("user_input","response")),
        ("context_precision",ContextPrecision(llm=judge),("user_input","reference","retrieved_contexts"))]
    # Score the same question across settings before spending quota on another.
    for question_id in dict.fromkeys(a["id"] for a in answers):
        group = [a for a in answers if a["id"]==question_id]
        for metric,scorer,fields in metrics:
            if metric=="context_precision" and "--judge-precision" not in sys.argv:
                continue
            await score_group(group,inputs,done,metric,scorer,fields,directory)


async def score_group(answers,inputs,done,metric,scorer,fields,directory):
    for answer in answers:
        s = inputs[answer["input_hash"]]
        if not s["answerable"] or (answer["key"],metric,JUDGE) in done:
            continue
        data = dict(user_input=s["question"],response=answer["answer"],
                    reference=s["reference"],retrieved_contexts=s["contexts"])
        result = await scorer.ascore(**{k:data[k] for k in fields})
        value = float(result.value)
        if not math.isfinite(value):
            raise ValueError(f"Invalid {metric} score")
        append("scores.jsonl",dict(key=answer["key"],judge=JUDGE,metric=metric,value=value),directory)
        print(s["id"],s["label"],metric,round(value,4),flush=True)


if __name__=="__main__":
    try:
        asyncio.run(main())
    except QuotaReached as e:
        print(e,flush=True)
