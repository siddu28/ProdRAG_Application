import os
from dotenv import load_dotenv
from app.runtime import PRODUCTION

class Settings:
    LOCAL_RAG = os.getenv("LOCAL_RAG", "false").lower() == "true"
    if LOCAL_RAG:
        os.environ.update(LOCAL_MODE="true", LANGSMITH_TRACING="false")
        WARM_MODELS = os.getenv("RAG_WARM_MODELS", "true").lower() == "true"
        BGE_THREADS = int(os.getenv("RAG_BGE_THREADS", "2"))
        INJECTION_THREADS = int(os.getenv("RAG_INJECTION_THREADS", "4"))
        if min(BGE_THREADS, INJECTION_THREADS) < 1:
            raise ValueError("Model thread counts must be positive")
    CACHE_ENABLED = LOCAL_RAG and os.getenv("USE_SEMANTIC_CACHE", "true").lower() == "true"
    SEMANTIC_ROUTING = LOCAL_RAG and os.getenv("SEMANTIC_ROUTING", "true").lower() == "true"
    GROQ_INTENT_FALLBACK = LOCAL_RAG and os.getenv("GROQ_INTENT_FALLBACK", "false").lower() == "true"
    LOCAL_GROQ_MODEL = os.getenv("LOCAL_GROQ_MODEL", "openai/gpt-oss-20b")
    VECTOR_SIZE = 384 if LOCAL_RAG else 768

    # --- GCP CONFIG ---
    PROJECT_ID = os.getenv("PROJECT_ID", "dmtxpress")
    LOCATION = os.getenv("LOCATION", "us-central1")
    GCP_DOC_AI_LOCATION = os.getenv("GCP_DOC_AI_LOCATION", "us")
    GCP_DOC_AI_PROCESSOR_ID = os.getenv("GCP_DOC_AI_PROCESSOR_ID")
    RAW_BUCKET = os.getenv("GCP_RAW_BUCKET", "rag-data-raw")
    PROCESSED_BUCKET = os.getenv("GCP_PROCESSED_BUCKET", "rag-data-processed")

    # --- VECTOR DB (QDRANT) ---
    QDRANT_URL = os.getenv("QDRANT_CLUSTER_ENDPOINT")
    QDRANT_API_KEY = os.getenv("QDRANT_API_KEY")
    QDRANT_COLLECTION = "enterprise_rag"
    TOKEN_INDEX = False
    if LOCAL_RAG:
        if not PRODUCTION:
            load_dotenv("storage/retrieval.env")
        PROFILE = os.getenv("LOCAL_RETRIEVAL_PROFILE", "legacy")
        if PROFILE not in ("legacy", "bge256_v1"):
            raise ValueError("Unknown LOCAL_RETRIEVAL_PROFILE")
        TOKEN_INDEX = PROFILE == "bge256_v1"
        QDRANT_URL = os.getenv("RAG_QDRANT_URL", "http://127.0.0.1:6333").rstrip("/")
        QDRANT_API_KEY = None
        QDRANT_COLLECTION = "enterprise_rag_local_bge256_v1" if TOKEN_INDEX else "enterprise_rag_local"
    DENSE_COLLECTION = QDRANT_COLLECTION
    HYBRID_COLLECTION = "enterprise_rag_local_bge256_hybrid_v1"
    RETRIEVAL_MODE = os.getenv("RETRIEVAL_MODE", "dense") if TOKEN_INDEX else "dense"
    HYBRID = RETRIEVAL_MODE == "hybrid"
    RERANK_MODE = os.getenv("RERANK_MODE", "off") if HYBRID else "tiny"
    if RETRIEVAL_MODE not in ("dense", "hybrid") or RERANK_MODE not in ("off", "tiny", "mini", "selective"):
        raise ValueError("Unsupported RETRIEVAL_MODE or RERANK_MODE")
    if HYBRID:
        QDRANT_COLLECTION = HYBRID_COLLECTION
    CANDIDATES = 30 if TOKEN_INDEX else 15
    FINAL_K = 10 if TOKEN_INDEX else 5

    # --- REASONING ENGINE (GROQ) ---
    GROQ_API_KEY = os.getenv("GROQ_API_KEY")
    GROQ_MODEL = "llama-3.3-70b-versatile"
    GROQ_FALLBACK_API_KEY = os.getenv("GROQ_FALLBACK_API_KEY")

    # --- LLM GATEWAY (PORTKEY) ---
    PORTKEY_API_KEY = os.getenv("PORTKEY_API_KEY")
    GROQ_SLUG =  "rag"     # primary: @rag/llama-3.3-70b-versatile
    GROQ_SLUG_2 = "brag"  # fallback: @brag/llama-3.1-8b-instant

    
    # --- OBSERVABILITY ---
    LANGSMITH_TRACING = os.getenv("LANGSMITH_TRACING", "true")
    LANGSMITH_API_KEY = os.getenv("LANGSMITH_API_KEY")
    LANGSMITH_PROJECT = os.getenv("LANGSMITH_PROJECT", "rag_scale_test")
    LANGSMITH_ENDPOINT = os.getenv("LANGSMITH_ENDPOINT", "https://api.smith.langchain.com")

# Apply LangChain environment variables for automatic tracing
os.environ["LANGCHAIN_TRACING_V2"] = os.getenv("LANGSMITH_TRACING", "true")
os.environ["LANGCHAIN_API_KEY"] = os.getenv("LANGSMITH_API_KEY", "")
os.environ["LANGCHAIN_PROJECT"] = os.getenv("LANGSMITH_PROJECT", "rag_scale_test")
os.environ["LANGCHAIN_ENDPOINT"] = os.getenv("LANGSMITH_ENDPOINT", "https://api.smith.langchain.com")

settings = Settings()
