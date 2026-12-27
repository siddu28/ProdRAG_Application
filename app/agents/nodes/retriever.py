import logfire
from langgraph.config import get_stream_writer
from app.agents.state import AgentState
from app.services.retrieval.qdrant_service import search_enterprise_knowledge
from app.services.retrieval.ranking_service import rerank_documents

def retrieve_node(state: AgentState):
    """
    Performs vector search and semantic reranking for technical queries.
    """
    query = state["current_query"]
    
    
    # Standard Retrieval Logic
    with logfire.span("Knowledge Retrieval"):
        progress = get_stream_writer()
        raw_results = search_enterprise_knowledge(query, limit=15, progress=progress, workspace=state.get("workspace"))
        if raw_results:
            progress(f"Found {len(raw_results)} chunks. Ranking by relevance")
        else:
            progress("No matching chunks found")
        logfire.info(f"Retrieved {len(raw_results)} candidates from Vector DB")
        
        doc_contents = [f"{doc['source']}\n{doc['content']}" for doc in raw_results]
        
        with logfire.span("Semantic Reranking", candidates=len(doc_contents)) as span:
            reranked_contents = rerank_documents(query, doc_contents, top_n=5)
            span.message = f"Semantic Reranking · {len(doc_contents)} candidates → {len(reranked_contents)} chunks"
            span.set_attribute("selected", len(reranked_contents))
            logfire.info(f"Reranking complete. Kept {len(reranked_contents)} chunks.")
            if reranked_contents:
                progress(f"Selected {len(reranked_contents)} chunks for the answer")
            
        formatted_docs = [f"CONTENT: {doc}" for doc in reranked_contents]
    
    return {
        "documents": formatted_docs,
        "status": f"Found technical context.",
        "plan": state["plan"] + ["Context Retrieved"]
    }
