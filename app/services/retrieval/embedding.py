from pathlib import Path
from app.config import settings

model = None
BATCH_SIZE = 50 

def get_embedding_model():
    global model
    if model is None:
        if settings.LOCAL_RAG:
            from fastembed import TextEmbedding
            folder = Path("storage/models/bge")
            model = TextEmbedding("BAAI/bge-small-en-v1.5", threads=4,
                                  specific_model_path=str(folder) if folder.is_dir() else None)
            return model
        import vertexai
        from vertexai.language_models import TextEmbeddingModel
        vertexai.init(project=settings.PROJECT_ID, location=settings.LOCATION)
        # Reverting to TextEmbeddingModel for stability
        model = TextEmbeddingModel.from_pretrained("text-embedding-004")
    return model

def embed_query(query: str):
    """Embeds a single query string using the stable Vertex AI API."""
    model = get_embedding_model()
    if settings.LOCAL_RAG:
        return next(model.query_embed(query)).tolist()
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
