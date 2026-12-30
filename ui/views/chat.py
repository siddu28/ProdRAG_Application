import json
import uuid

import requests
import streamlit as st

from workspace_api import api, base_url, headers, local

state = st.session_state
AI_AVATAR = ":material/smart_toy:"
USER_AVATAR = ":material/person:"


def new_chat():
    if local:
        # Keep blank drafts out of PostgreSQL until the first submission.
        state.thread = "new"
    else:
        state.thread = str(uuid.uuid4())
        state.chats[state.thread] = []


def delete_chat():
    if local:
        api(f"/conversations/{state.thread}", "delete")
        del state.thread
    else:
        del state.chats[state.thread]
        if state.chats:
            state.thread = next(reversed(state.chats))
        else:
            new_chat()


titles = state.titles
with st.sidebar:
    st.subheader("Conversations")
    if st.button("New conversation", icon=":material/add:", width="stretch"):
        new_chat()
        st.rerun()
    with st.container(height=260 if len(titles) > 5 else "content", border=False):
        for thread, title in titles.items():
            if st.button(title[:52] + ("..." if len(title) > 52 else ""), key=thread,
                         type="primary" if thread == state.thread else "secondary", width="stretch"):
                state.thread = thread
                st.rerun()
    if st.button("Delete this conversation", icon=":material/delete:", width="stretch",
                 disabled=state.thread == "new"):
        delete_chat()
        st.rerun()
    inspect_history = local and st.toggle("View stored messages", key="inspect_history")


if local:
    messages = [] if state.thread == "new" else api(f"/conversations/{state.thread}")
else:
    messages = state.chats[state.thread]
if inspect_history:
    st.subheader("PostgreSQL history")
    st.caption(f"Conversation ID: {state.thread}")
    if messages:
        st.dataframe([{"Time": m["created_at"], "Role": m["role"], "Message": m["content"],
                       "Cache": m.get("cache", "")} for m in messages], hide_index=True)
        with st.expander("Full message records"):
            st.json(messages, expanded=1)
    else:
        st.info("This conversation has no saved messages.")
    st.stop()
if not messages:
    st.title("Ask your documents")
    st.write("Search the sample library or upload files on the Documents page." if local else "Search the knowledge base.")


def render_message(message):
    avatar = AI_AVATAR if message["role"] == "assistant" else USER_AVATAR
    with st.chat_message(message["role"], avatar=avatar):
        render_content(message)


def render_content(message):
    if message.get("status") == "Restricted":
        st.info(message["content"])
        return
    preferred = message.get("conflict") == "preferred" and message.get("status") in {"Primary source", "Source conflict"}
    if preferred:
        content = message["content"]
        note = message.get("reference_note")
        # Older transcripts stored the two ordered quotes together.
        if message["status"] == "Source conflict":
            parts = content.split("\n\n", 2)
            if len(parts) == 3:
                content, note = parts[1:]
        st.text(content)
        if note:
            with st.expander("Why the primary source was used", expanded=False):
                st.text(note)
    elif message.get("status") == "Source conflict":
        st.warning("Source conflict")
        st.text(message["content"])
    else:
        st.markdown(message["content"])
    sources = message.get("sources", [])
    if "seconds" in message:
        cache = message.get("cache")
        label = f"{cache.title()} cache hit" if cache else ("Knowledge base" if sources else "Conversation")
        if message.get("status") in {"Account memory", "Assistant guidance", "Blocked by guardrails.", "Conversation history",
                                     "No eligible version", "Clarify document date", "Insufficient evidence"}:
            label = message["status"]
        if preferred:
            label = "Primary source"
        elif message.get("status") in {"Saved experiences", "Source conflict"}:
            label = message["status"]
        elif not cache and sources and any("combining ranks with RRF" in step for step in message.get("steps", [])):
            label = "Hybrid search (dense + BM25)"
        if message.get("episode_count"):
            label += f" · {message['episode_count']} saved experiences"
        calls = "model call" if message["calls"] == 1 else "model calls"
        st.caption(f"{message['seconds']:.2f} s  ·  {message['calls']} {calls}  ·  "
                   f"{message['tokens']:,} tokens  ·  {label}")
        with st.expander(f"How this answer was found · {len(message['steps'])} steps"):
            for index, step in enumerate(message["steps"], 1):
                st.write(f"{index}. {step}")
            if message.get("trace_id"):
                st.caption("Logfire trace ID")
                st.code(message["trace_id"], language=None)
    if sources:
        names = list(dict.fromkeys(chunk.removeprefix("CONTENT: ").splitlines()[0] for chunk in sources))
        answer = content if preferred else message["content"]
        cited = [name for name in names if name.casefold() in answer.casefold()]
        with st.container(border=True):
            st.markdown("**Cited sources**" if cited else "**Retrieved documents**")
            for name in cited or names:
                st.text(name)
        with st.expander(f"Retrieved chunks ({len(sources)})", expanded=False):
            for i, chunk in enumerate(sources, 1):
                header, _, body = chunk.removeprefix("CONTENT: ").partition("\n")
                if i > 1:
                    st.divider()
                st.caption(f"Chunk {i} of {len(sources)}")
                st.text(header)
                if body:
                    st.code(body, language=None, wrap_lines=True)
    if local and message["role"] == "assistant" and "id" in message:
        if message.get("automatic"):
            st.caption("Automatically saved · " + ", ".join(message["automatic"]) + " · Manage memories")
        suggestion = message.get("suggestion")
        if suggestion and not any(m["body"] == suggestion["body"] for m in memories):
            st.caption("Remember across chats? " + suggestion["body"])
            if st.button("Save to memory", key=f"approve-{message['id']}"):
                api("/memories", "post", suggestion)
                st.rerun()
        if sources and not cache and not message.get("conflict"):
            if st.button("Save as experience", key=f"episode-{message['id']}",
                         help="Remember this question and answer for related future chats."):
                api(f"/memories/episodes/{message['id']}", "post")
                st.toast("Saved under Manage memories.")


def request_answer(prompt, status):
    payload = {"q": prompt, "thread_id": state.thread}
    with requests.post(f"{base_url}/query/stream", json=payload, headers=headers(), stream=True, timeout=120) as response:
        response.raise_for_status()
        for line in response.iter_lines(chunk_size=1):
            if not line:
                continue
            event = json.loads(line)
            if "progress" in event:
                status.update(label=event["progress"] + "...")
                status.write(event["progress"])
            elif "result" in event:
                return event["result"]
    raise ValueError("Missing final answer")


memories = api("/memories") if local and any(m.get("suggestion") for m in messages) else []
for message in messages:
    render_message(message)

can_ask = not local or {"chat.ask", "documents.read"} <= state.permissions
if prompt := st.chat_input("Ask about your documentation...", disabled=not can_ask):
    if local and state.thread == "new":
        state.thread = api("/conversations", "post")["id"]
        st.query_params["chat"] = state.thread
    user_message = {"role": "user", "content": prompt}
    messages.append(user_message)
    render_message(user_message)

    with st.chat_message("assistant", avatar=AI_AVATAR):
        placeholder = st.empty()
        status = placeholder.status("Starting...", expanded=True)
        try:
            data = request_answer(prompt, status)
        except (requests.RequestException, ValueError):
            status.update(label="Could not load the answer. Please try again.", state="error")
            st.stop()

        placeholder.empty()
        if data.get("status") == "error":
            st.error(data["answer"])
        elif local and data.get("status") == "Blocked by guardrails.":
            st.warning(data["answer"])
        else:
            if not local:
                messages.append({"role": "assistant", "content": data["answer"], **data})
            st.rerun()
