from app.config import settings

if settings.LOCAL_RAG:
    from time import monotonic
    import logfire
    from langchain_openai import ChatOpenAI
    from openai import RateLimitError

    def _client(name):
        return ChatOpenAI(
            base_url="https://api.groq.com/openai/v1",
            api_key=settings.GROQ_API_KEY,
            model=name,
            temperature=0,
            timeout=25,
            max_retries=0,
            use_responses_api=False,
            extra_body={"reasoning_effort": "low"},
        )

    class GroqChat:
        def __init__(self):
            self.primary = _client(settings.LOCAL_GROQ_MODEL)
            self.fallback = _client("openai/gpt-oss-120b")
            self.retry_at = 0

        def invoke(self, prompt):
            if monotonic() >= self.retry_at:
                try:
                    return self.primary.invoke(prompt)
                except RateLimitError as error:
                    if settings.LOCAL_GROQ_MODEL == "openai/gpt-oss-120b":
                        raise
                    delay = error.response.headers.get("retry-after", "")
                    self.retry_at = monotonic() + (int(delay) if delay.isdigit() else 60)
                    logfire.warning("Groq rate limit. Using GPT-OSS 120B")
            return self.fallback.invoke(prompt)

    _chat = GroqChat()

    def get_langchain_llm(feature="rag"):
        return _chat
else:
    from app.gateway.client import get_langchain_llm, portkey_client, extract_cache_status
