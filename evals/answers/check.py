"""Check availability without logging credentials or sending documents."""
import os
from openai import OpenAI
from app.config import settings

BASE = "https://api.groq.com/openai/v1"
JUDGE = os.getenv("PHASE7_JUDGE_MODEL","openai/gpt-oss-120b")


def connection(judge=False):
    key = os.getenv("JUDGE_GROQ") if judge else None
    return OpenAI(base_url=BASE,api_key=key or settings.GROQ_API_KEY,timeout=60,max_retries=0)


if __name__=="__main__":
    for judge,model in [(False,settings.LOCAL_GROQ_MODEL),(True,JUDGE)]:
        try:
            r = connection(judge).chat.completions.with_raw_response.create(
                model=model,messages=[{"role":"user","content":"Reply with OK."}],max_completion_tokens=64)
            print(model,r.status_code,{k:v for k,v in r.headers.items() if k.startswith("x-ratelimit")})
        except Exception as e:
            print(model,type(e).__name__,getattr(e,"status_code",None),getattr(e,"code",None),
                  type(e.__cause__).__name__)
