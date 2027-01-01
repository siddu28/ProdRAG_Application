from app.config import settings

if settings.LOCAL_RAG:
    from langchain_openai import ChatOpenAI
    from .groq_pool import GroqChat, provider_budget

    def _client(name):
        return ChatOpenAI(
            base_url="https://api.groq.com/openai/v1",
            api_key=settings.GROQ_API_KEY,
            model=name,
            temperature=0,
            timeout=25,
            max_retries=0,
            use_responses_api=False,
            extra_body={"reasoning_effort": "none" if name.startswith("qwen/") else "low"},
        )

    models = dict.fromkeys([settings.LOCAL_GROQ_MODEL, "openai/gpt-oss-120b", "qwen/qwen3.8-27b"])
    _chat = GroqChat({name: _client(name) for name in models}, before_call=provider_budget)

    def get_langchain_llm(feature="rag"):
        return _chat
else:
    from app.gateway.client import get_langchain_llm, portkey_client, extract_cache_status
