from app.agents.state import AgentState, recent_history
from app.agents.name_memory import is_name_request
from app.tracing import invoke
from app.gateway import get_langchain_llm
import logfire

# Portkey-backed LLM: fallback + cache + retry — same .invoke() interface as ChatGroq
llm = get_langchain_llm(feature="planner")

def planner_node(state: AgentState):
    history = recent_history(state)
    
    user_message = state["messages"][-1]["content"] if state["messages"] else ""
    if is_name_request(user_message):
        logfire.info("Planner routed name request to conversation memory")
        return {
            "current_query": "CONVERSATIONAL",
            "status": "Using conversation memory",
            "plan": ["Intent: Name memory", "Retrieval: Skipped"],
        }
    
    prompt = f"""
    You are an intelligent Assistant Planner. 
    Analyze the conversation history and the latest user message.
    
    CONVERSATION HISTORY:
    {history}
    
    LATEST MESSAGE:
    "{user_message}"
    
    Task:
    1. For greetings, personal introductions, requests to remember a preference or questions answered from conversation history, saved facts or past episodes, respond with 'CONVERSATIONAL'.
    2. For all other questions, output one standalone search query. Preserve names and identifiers exactly. Include relevant context for follow-ups.
    
    Output ONLY 'CONVERSATIONAL' or the search query.
    """
    
    with logfire.span("Planner Decision"):
        decision = invoke(llm, prompt, "planner").strip()
        logfire.info("Planner route", conversational=decision == "CONVERSATIONAL")
    
    if decision == "CONVERSATIONAL":
        return {
            "current_query": "CONVERSATIONAL",
            "status": "Handling conversationally (using memory)...",
            "plan": ["Intent: Conversational/Memory", "Retrieval: Skipped"]
        }
    
    return {
        "current_query": decision,
        "status": f"Technical research needed. Searching for: {decision}",
        "plan": ["Intent: Technical", f"Search Term: {decision}"]
    }
