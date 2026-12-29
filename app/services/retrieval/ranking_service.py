from functools import lru_cache
from app.config import settings
import time
import logfire
from flashrank import Ranker, RerankRequest

# Lazy initialization - Ranker is loaded on first use to ensure logfire.configure() has run
_ranker = None


def _get_ranker() -> Ranker:
    """
    Initializes the FlashRank engine lazily. 
    FlashRank uses a local ONNX model (ms-marco-MiniLM-L-6-v2) for ultra-fast reranking.
    """
    global _ranker
    if _ranker is None:
        logfire.info("Initializing FlashRank Model (TinyBERT) locally...")
        try:
            # We use a specific cache directory to avoid permission issues in production
            _ranker = Ranker(cache_dir="storage/models" if settings.LOCAL_RAG else "/tmp/flashrank")
        except Exception:
            _ranker = Ranker()
    return _ranker



def rerank_documents(query: str, documents: list[str], top_n: int = 5, *, on_score=None) -> list[str]:
    """
    Refines retrieval results by re-scoring documents against the query semantically.
    
    Why FlashRank? 
    Standard vector search (Cosine Similarity) is fast but mathematically "fuzzy."
    FlashRank uses a Cross-Encoder approach which is much more precise but usually slow.
    FlashRank solves this by using highly optimized, quantized ONNX models locally.
    """
    if not documents:
        return []

    start_time = time.time()
    logfire.info(f"[Reranker] Sending {len(documents)} docs to FlashRank Cross-Encoder...")

    try:
        ranker = _get_ranker()
        
        # FlashRank expects a list of dictionaries with 'id' and 'text'
        passages = [
            {"id": i, "text": doc}
            for i, doc in enumerate(documents)
        ]

        request = RerankRequest(query=query, passages=passages)
        results = ranker.rerank(request)
        
        # Results are returned sorted by highest semantic score first
        reranked_docs = []
        for res in results[:top_n]:
            reranked_docs.append(res['text'])

        duration = time.time() - start_time
        top_score = results[0]['score'] if results else 'N/A'
        if on_score and results:
            on_score(float(top_score))
        logfire.info(f"[Reranker] Done in {duration:.2f}s. Top semantic score: {top_score}")
        
        return reranked_docs

    except Exception as e:
        logfire.error(f"[Reranker] Semantic Reranking Failed: {e}")
        # Fallback to the original Qdrant order to ensure the user still gets an answer
        return documents[:top_n]


@lru_cache(maxsize=1)
def mini_model():
    from pathlib import Path
    import onnxruntime as ort
    from tokenizers import Tokenizer

    root = Path("storage/models/minilm-l6")
    tokenizer = Tokenizer.from_file(str(root / "tokenizer.json"))
    tokenizer.enable_truncation(max_length=512)
    tokenizer.enable_padding()
    options = ort.SessionOptions()
    options.intra_op_num_threads = 3
    options.inter_op_num_threads = 1
    session = ort.InferenceSession(str(root / "model.onnx"), options, providers=["CPUExecutionProvider"])
    return tokenizer, session


def rerank_mini(query, documents, top_n):
    import numpy as np
    try:
        with logfire.span("MiniLM reranking", candidates=len(documents)):
            tokenizer, session = mini_model()
            attrs = {"input_ids":"ids", "attention_mask":"attention_mask", "token_type_ids":"type_ids"}
            scores = []
            for i in range(0, len(documents), 10):
                batch = tokenizer.encode_batch([(query, d) for d in documents[i:i+10]])
                feed = {field.name:np.asarray([getattr(t,attrs[field.name]) for t in batch], dtype=np.int64)
                        for field in session.get_inputs()}
                scores.extend(session.run(None, feed)[0].reshape(-1).tolist())
            if len(scores) != len(documents) or not np.isfinite(scores).all():
                raise ValueError("Invalid MiniLM response")
            return [documents[i] for i in sorted(range(len(scores)), key=lambda j:-scores[j])[:top_n]]
    except Exception as error:
        logfire.warning("MiniLM unavailable, keeping retrieval order", reason=type(error).__name__)
        return documents[:top_n]
