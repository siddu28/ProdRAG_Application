from typing import TypedDict, List, Annotated
import operator
from contextvars import ContextVar

# Supply account data for one invocation only, outside checkpoint serialization.
prompt_memory = ContextVar("prompt_memory", default=None)


class AgentState(TypedDict):
    # Using Annotated with operator.add ensures that messages 
    # are appended to the history rather than replaced.
    messages: Annotated[List[dict], operator.add]
    workspace: str
    visible_versions: List[str]
    conversation_name: str | None
    current_query: str
    search_mode: str
    search_queries: List[str]
    documents: List[str]
    uncertain_evidence: bool
    plan: List[str]
    status: str
    final_answer: str


def recent_history(state, budget=5000, use_memory=True):
    """Limit prompt size independently of the complete PostgreSQL transcript."""
    if use_memory and prompt_memory.get() is not None:
        return prompt_memory.get()
    parts = []
    for message in reversed(state["messages"][:-1]):
        line = f"{message['role'].title()}: {message['content']}\n"
        parts.append(line[:budget])
        budget -= len(line)
        if budget <= 0:
            break
    return "".join(reversed(parts))
