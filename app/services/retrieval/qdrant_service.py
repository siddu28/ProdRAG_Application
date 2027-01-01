import logfire
from qdrant_client import QdrantClient
from qdrant_client.http import models
from app.config import settings
from app.services.retrieval.embedding import get_embedding_model, embed_query


# Initialize Qdrant Client
client = QdrantClient(
    url=settings.QDRANT_URL,
    timeout=8 if settings.LOCAL_RAG else None,
    api_key=settings.QDRANT_API_KEY
)

def search_enterprise_knowledge(query: str, limit: int = 8, progress=None, workspace=None, versions=None,
                                shared_versions=()):
    """
    Performs a high-precision search in the enterprise knowledge base.
    Uses the modern query_points interface.
    """
    try:
        if progress:
            progress("Embedding your query")
        with logfire.span("Embed retrieval query"):
            query_vector = embed_query(query)
        if progress:
            progress("Searching Qdrant for relevant chunks")

        # Using query_points - the modern standard for Qdrant
        filters = None
        if settings.LOCAL_RAG:
            visible = [models.IsEmptyCondition(is_empty=models.PayloadField(key="workspace"))]
            if workspace:
                visible.append(models.FieldCondition(key="workspace", match=models.MatchValue(value=workspace)))
            # Authorize individual published versions, never the publisher's whole workspace.
            allowed = set(versions or ()).intersection(shared_versions) if settings.TOKEN_INDEX else set()
            if allowed:
                visible.append(models.FieldCondition(key="version_id", match=models.MatchAny(any=list(allowed))))
            filters = models.Filter(should=visible)
            if settings.TOKEN_INDEX:
                if versions == []:
                    return []
                filters.must = [models.FieldCondition(key="version_id", match=models.MatchAny(any=versions))
                                if versions is not None else
                                models.IsEmptyCondition(is_empty=models.PayloadField(key="version_id"))]
        disagree = False
        def read():
            if settings.HYBRID:
                from app.services.retrieval.hybrid import search
                return search(client, query, query_vector, filters, limit, progress)
            with logfire.span("Qdrant vector search", limit=limit):
                return client.query_points(collection_name=settings.QDRANT_COLLECTION,
                    query=query_vector, query_filter=filters, limit=limit, with_payload=True).points, False

        if settings.LOCAL_RAG:
            from app.services.recovery import read_search
            points, disagree = read_search(read)
        else:
            points, disagree = read()

        results = []
        for res in points:
            if settings.LOCAL_RAG:
                if settings.TOKEN_INDEX and versions is not None and res.payload.get("version_id") not in versions:
                    continue
                owner = res.payload.get("workspace")
                if owner and owner != workspace and res.payload.get("version_id") not in allowed:
                    continue
                if str(res.payload.get("source_type", "")).startswith("uploads/") and not owner:
                    continue
            results.append({
                "version_id": res.payload.get("version_id"),
                "content": res.payload.get("text", ""),
                "source": res.payload.get("source", "Unknown"),
                "score": res.score, "disagree": disagree
            })
        
        return results
    except Exception as e:
        logfire.error("Document search failed", kind=type(e).__name__)
        if settings.LOCAL_RAG:
            raise
        return []
