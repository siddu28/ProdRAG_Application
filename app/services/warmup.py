"""Exercise CPU inference before serving traffic, without external model calls."""
import logging
from time import perf_counter

import logfire

from app.config import settings


def warm_models():
    from app.agents import semantic_router
    from app.guardrails import injection
    from app.services.retrieval.embedding import embed_query

    def warm_embeddings():
        if len(embed_query("Kubernetes deployments")) != settings.VECTOR_SIZE:
            raise RuntimeError("BGE output dimension does not match the retrieval index")

    def warm_scanner():
        tokenizer, session = injection.load()
        injection.score(session, tokenizer.encode("Kubernetes deployments"))

    stages = [("BGE", warm_embeddings), ("DeBERTa", warm_scanner)]
    if settings.SEMANTIC_ROUTING:
        stages.append(("Intent examples", semantic_router.prototypes))
    for name, task in stages:
        start = perf_counter()
        with logfire.span("Prepare local model", component=name):
            task()
        logging.getLogger("uvicorn.error").info("%s ready in %.3fs", name, perf_counter()-start)
