from itertools import zip_longest

import logfire
from app.config import settings
from app.guardrails.frameworks import passages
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
    if settings.LOCAL_RAG and len(state["plan"]) > 1:
        progress(state["plan"][1])
    with logfire.span("Knowledge Retrieval", searches=len(queries)) as span:
        ranked = []
        scores = []
        provenance = {}
        groups = state.get("period_groups") or [None]
        covered = set()
        for index, query in enumerate(queries, 1):
            if len(queries) > 1:
                progress(f"Searching part {index} of {len(queries)}")
            for pos, group in enumerate(groups):
                if group:
                    progress("Searching versions for " + next(iter(group.values())).split(" |")[0])
                hits = search_and_rank(query, state, progress, scores.append, group, provenance)
                if hits:
                    covered.add(pos)
                ranked.append(hits)
        # Interleave by rank so one part cannot crowd out all the other evidence.
        combined = dict.fromkeys(doc for row in zip_longest(*ranked) for doc in row if doc)
        selected = list(combined)[:settings.FINAL_K]
        if len(covered) < len(groups):
            selected = []
        if settings.TOKEN_INDEX:
            from app.services.retrieval.token_budget import pack
            formatted_docs = pack(selected)
        else:
            formatted_docs = [f"CONTENT: {doc}" for doc in selected]
        if formatted_docs:
            progress(f"Selected {len(formatted_docs)} chunks for the answer")
        uncertain = bool(state.get("period_groups")) or len(scores) != len(queries) or any(score < .85 for score in scores)
        span.set_attribute("review_recommended", uncertain)

    return {
        "documents": formatted_docs,
        "source_versions": [provenance.get(doc, "") for doc in selected[:len(formatted_docs)]],
        "uncertain_evidence": uncertain,
        "status": "Finished document search.",
        "plan": state["plan"] + ["Context Retrieved"]
    }


def search_and_rank(query, state, progress, on_score=None, group=None, provenance=None):
    with logfire.span("Search and rank"):
        shared = [vid for vid, meta in state.get("library_meta", {}).items() if meta["shared"]]
        raw_results = search_enterprise_knowledge(query, limit=settings.CANDIDATES, progress=progress,
                                                  **({"shared_versions": shared} if shared else {}),
                                                  workspace=state.get("workspace"),
                                                  versions=list(group) if group else state.get("visible_versions"))
        if settings.LOCAL_RAG:
            with logfire.span("Retrieval guardrails", candidates=len(raw_results)) as check:
                if raw_results:
                    progress("Screening retrieved passages for unsafe instructions")
                # In fusion order, later candidates cannot displace an accepted top-k.
                limit = settings.FINAL_K if settings.HYBRID and settings.RERANK_MODE == "off" else None
                safe = passages(raw_results, limit=limit)
                check.set_attribute("accepted", len(safe))
                raw_results = safe
        if raw_results:
            progress(f"Found {len(raw_results)} screened candidates")
        else:
            progress("No matching chunks found")
        logfire.info(f"Retrieved {len(raw_results)} candidates from Vector DB")
        
        doc_contents = []
        for doc in raw_results:
            prefix = f"Publication window: {group[doc['version_id']]}\n" if group else ""
            entry = f"{doc['source']}\n{prefix}{doc['content']}"
            if provenance is not None:
                provenance.setdefault(entry, doc.get("version_id", ""))
            doc_contents.append(entry)
        
        if settings.HYBRID:
            mode = settings.RERANK_MODE
            skip = mode == "off" or (mode == "selective" and not (raw_results and raw_results[0]["disagree"]))
            # Fusion scores and MiniLM logits are not calibrated TinyBERT confidence.
            # Leave on_score unset so the responder requests a grounding check.
            with logfire.span("Hybrid ranking decision", mode=mode, skipped=skip,
                              candidates=len(doc_contents)):
                if skip or not doc_contents:
                    progress("Using retrieval order without reranking")
                    return doc_contents[:settings.FINAL_K]
                if mode in ("mini", "selective"):
                    from app.services.retrieval.ranking_service import rerank_mini
                    progress("Reranking with MiniLM")
                    return rerank_mini(query, doc_contents[:20], settings.FINAL_K)
                doc_contents = doc_contents[:20]
        progress("Reranking with FlashRank")
        with logfire.span("Semantic Reranking", candidates=len(doc_contents)) as span:
            reranked_contents = rerank_documents(query, doc_contents, top_n=settings.FINAL_K, on_score=on_score)
            span.message = f"Semantic Reranking · {len(doc_contents)} candidates → {len(reranked_contents)} chunks"
            span.set_attribute("selected", len(reranked_contents))
            logfire.info(f"Reranking complete. Kept {len(reranked_contents)} chunks.")
            return reranked_contents
