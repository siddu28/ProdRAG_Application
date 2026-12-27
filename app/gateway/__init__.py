from app.config import settings

if settings.LOCAL_RAG:
    from langchain_openai import ChatOpenAI

    def get_langchain_llm(feature="rag"):
        return ChatOpenAI(
            base_url="https://api.groq.com/openai/v1",
            api_key=settings.GROQ_API_KEY,
            model=settings.LOCAL_GROQ_MODEL,
            temperature=0,
            timeout=25,
            max_retries=1,
            use_responses_api=False,
            extra_body={"reasoning_effort": "low"},
        )
else:
    from app.gateway.client import get_langchain_llm, portkey_client, extract_cache_status
