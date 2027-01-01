from pathlib import Path
from contextvars import ContextVar
from threading import Lock
from time import perf_counter
from app.config import settings

model = None
_initialization = Lock()
query_scope = ContextVar("query_scope", default=None)
BATCH_SIZE = 50

def get_embedding_model():
    global model
    if model is not None:
        return model
    with _initialization:
        if model is not None:
            return model
        if settings.LOCAL_RAG:
            from fastembed import TextEmbedding
            folder = Path("storage/models/bge")
            model = TextEmbedding("BAAI/bge-small-en-v1.5", threads=settings.BGE_THREADS,
                                  specific_model_path=str(folder) if folder.is_dir() else None)
            return model
        import vertexai
        from vertexai.language_models import TextEmbeddingModel
        vertexai.init(project=settings.PROJECT_ID, location=settings.LOCATION)
        # Reverting to TextEmbeddingModel for stability
        model = TextEmbeddingModel.from_pretrained("text-embedding-004")
    return model

def embed_query(query: str):
    """Reuse identical query vectors only within the current answer."""
    model = get_embedding_model()
    if settings.LOCAL_RAG:
        scope = query_scope.get()
        if scope is None:
            return next(model.query_embed(query)).tolist()
        vectors, timings = scope
        if query in vectors:
            timings["embedding_reuses"] += 1
            return vectors[query].copy()
        start = perf_counter()
        vector = next(model.query_embed(query)).tolist()
        timings["embedding_ms"] += round((perf_counter() - start)*1000, 2)
        timings["embedding_calls"] += 1
        if len(vectors) < 16:
            vectors[query] = vector.copy()
        return vector
    embeddings = model.get_embeddings([query])
    return embeddings[0].values

def embed_texts(texts: list[str]):
    """Embeds a list of text strings in batches."""
    model = get_embedding_model()
    if settings.LOCAL_RAG:
        return [vector.tolist() for vector in model.passage_embed(texts, batch_size=16)]
    all_embeddings = []

    for i in range(0, len(texts), BATCH_SIZE):
        batch = texts[i:i+BATCH_SIZE]
        embeddings = model.get_embeddings(batch)
        all_embeddings.extend([e.values for e in embeddings])

    return all_embeddings
