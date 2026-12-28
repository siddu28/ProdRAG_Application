from itertools import zip_longest

import logfire
from app.config import settings
from langgraph.config import get_stream_writer
from app.agents.state import AgentState
from app.services.retrieval.qdrant_service import search_enterprise_knowledge
from app.services.retrieval.ranking_service import rerank_documents

def retrieve_node(state: AgentState):
    """
    Performs vector search and semantic reranking for technical queries.
    """
    queries = state.get("search_queries") or [state["current_query"]]
    progress = get_stream_writer()
    with logfire.span("Knowledge Retrieval", searches=len(queries)):
        ranked = []
        for index, query in enumerate(queries, 1):
            if len(queries) > 1:
                progress(f"Searching part {index} of {len(queries)}")
            ranked.append(search_and_rank(query, state, progress))
        # Interleave by rank so one part cannot crowd out all the other evidence.
        combined = dict.fromkeys(doc for row in zip_longest(*ranked) for doc in row if doc)
        selected = list(combined)[:settings.FINAL_K]
        if settings.TOKEN_INDEX:
            from app.services.retrieval.token_budget import pack
            formatted_docs = pack(selected)
        else:
            formatted_docs = [f"CONTENT: {doc}" for doc in selected]
        if formatted_docs:
            progress(f"Selected {len(formatted_docs)} chunks for the answer")

    return {
        "documents": formatted_docs,
        "status": "Finished document search.",
        "plan": state["plan"] + ["Context Retrieved"]
    }


def search_and_rank(query, state, progress):
    with logfire.span("Search and rank"):
        raw_results = search_enterprise_knowledge(query, limit=settings.CANDIDATES, progress=progress, workspace=state.get("workspace"))
        if raw_results:
            progress(f"Found {len(raw_results)} chunks. Ranking by relevance")
        else:
            progress("No matching chunks found")
        logfire.info(f"Retrieved {len(raw_results)} candidates from Vector DB")
        
        doc_contents = [f"{doc['source']}\n{doc['content']}" for doc in raw_results]
        
        with logfire.span("Semantic Reranking", candidates=len(doc_contents)) as span:
            reranked_contents = rerank_documents(query, doc_contents, top_n=settings.FINAL_K)
            span.message = f"Semantic Reranking · {len(doc_contents)} candidates → {len(reranked_contents)} chunks"
            span.set_attribute("selected", len(reranked_contents))
            logfire.info(f"Reranking complete. Kept {len(reranked_contents)} chunks.")
            return reranked_contents
