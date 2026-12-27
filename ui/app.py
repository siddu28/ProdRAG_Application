import os
import streamlit as st
import requests
import json
import uuid
from dotenv import load_dotenv


# Load environment variables explicitly from the root directory
env_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".env"))
load_dotenv(dotenv_path=env_path)


local = os.getenv("LOCAL_RAG", "false").lower() == "true"


base_url = os.getenv("BACKEND_URL", "http://127.0.0.1:8000").rstrip("/")
st.set_page_config(page_title="Enterprise RAG", page_icon=":material/forum:", layout="centered")
AI_AVATAR = ":material/smart_toy:"
USER_AVATAR = ":material/person:"
state = st.session_state


def new_chat():
    state.thread = str(uuid.uuid4())
    state.chats[state.thread] = []


def switch_chat(thread):
    state.thread = thread


if "chats" not in state:
    state.session = str(uuid.uuid4())
    state.chats = {}
    state.files = {}
    new_chat()


def delete_chat():
    if local:
        try:
            response = requests.delete(f"{base_url}/conversations/{state.session}/{state.thread}", timeout=15)
            response.raise_for_status()
        except requests.RequestException:
            st.error("Could not delete this conversation. Please retry.")
            return
    del state.chats[state.thread]
    if state.chats:
        state.thread = next(reversed(state.chats))
    else:
        new_chat()


def process_documents(files):
    for file in files:
        if file.size > 10 * 1024 * 1024:
            st.error(f"{file.name} exceeds 10 MB.")
            continue
        with st.spinner(f"Indexing {file.name}..."):
            try:
                r = requests.post(f"{base_url}/documents/{state.session}",
                                  files={"file": (file.name, file.getvalue())}, timeout=300)
                if r.ok:
                    state.files[file.name] = r.json()["chunks"]
                else:
                    st.error(r.json().get("detail", "Indexing failed."))
            except (requests.RequestException, ValueError):
                st.error("Could not index the file. Check the backend and retry.")


with st.sidebar:
    st.subheader("Conversations")
    st.button("New conversation", icon=":material/add:", on_click=new_chat, width="stretch")
    for thread, history in reversed(state.chats.items()):
        title = history[0]["content"] if history else "New chat"
        st.button(title[:52] + ("..." if len(title) > 52 else ""), key=thread,
                  type="primary" if thread == state.thread else "secondary",
                  on_click=switch_chat, args=(thread,), width="stretch")
    st.button("Delete this conversation", icon=":material/delete:", on_click=delete_chat, width="stretch")
    if local:
        st.divider()
        st.subheader("Knowledge Base")
        files = st.file_uploader("Upload documents", type=["pdf", "txt", "md", "csv", "html", "htm", "docx", "pptx"],
                                 accept_multiple_files=True)
        if st.button("Process Documents", type="primary", width="stretch", disabled=not files):
            process_documents(files)
        for name, count in state.files.items():
            st.caption(f"{name} / {count} chunks indexed")
        st.caption("The sample library is ready. Uploads apply to all chats in this session and stay on local disk after chat deletion.")
        st.caption("Groq receives questions and relevant passages. Logfire records processing stages and file metadata.")


messages = state.chats[state.thread]
if not messages:
    st.title("Ask your documents")
    st.write("Search the sample library or add your own files in the sidebar.")


def render_message(message):
    avatar = AI_AVATAR if message["role"] == "assistant" else USER_AVATAR
    with st.chat_message(message["role"], avatar=avatar):
        render_content(message)


def render_content(message):
    st.markdown(message["content"])
    sources = message.get("sources", [])
    if "seconds" in message:
        cache = message.get("cache")
        label = f"{cache.title()} cache hit" if cache else ("Knowledge base" if sources else "Conversation")
        calls = "model call" if message["calls"] == 1 else "model calls"
        st.caption(f"{message['seconds']:.2f} s  ·  {message['calls']} {calls}  ·  "
                   f"{message['tokens']:,} tokens  ·  {label}")
        with st.expander(f"How this answer was found · {len(message['steps'])} steps"):
            for index, step in enumerate(message["steps"], 1):
                st.write(f"{index}. {step}")
    if sources:
        names = list(dict.fromkeys(chunk.removeprefix("CONTENT: ").splitlines()[0] for chunk in sources))
        cited = [name for name in names if name.casefold() in message["content"].casefold()]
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


def request_answer(prompt, status):
    payload = {"q": prompt, "thread_id": state.thread, "session": state.session}
    with requests.post(f"{base_url}/query/stream", json=payload, stream=True, timeout=120) as response:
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


for message in messages:
    render_message(message)

if prompt := st.chat_input("Ask about your documentation..."):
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
        else:
            messages.append({"role": "assistant", "content": data["answer"], **data})
            st.rerun()
