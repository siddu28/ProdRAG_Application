import os
import streamlit as st
import requests
import json
import uuid
import logfire
from dotenv import load_dotenv


# Load environment variables explicitly from the root directory
env_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".env"))
load_dotenv(dotenv_path=env_path)


local = os.getenv("LOCAL_RAG", "false").lower() == "true"


@st.cache_resource
def configure_logging(local):
    if local:
        logfire.configure(send_to_logfire=False)
    else:
        logfire.configure(token=os.getenv("LOGFIRE_TOKEN"))


# --- PAGE CONFIG ---
st.set_page_config(
    page_title="Enterprise Agentic RAG",
    page_icon="🤖",
    layout="wide",
)

try:
    configure_logging(local)
except Exception:
    st.warning("Logging is unavailable.")

# --- AVATARS ---
AI_AVATAR = "🤖"
USER_AVATAR = "👤"


# --- SESSION MANAGEMENT ---
if "session_id" not in st.session_state:
    st.session_state.session_id = str(uuid.uuid4())
    logfire.info(f"New User Session Created: {st.session_state.session_id}")

if "messages" not in st.session_state:
    st.session_state.messages = []


# --- SIDEBAR ---
with st.sidebar:
    st.title("Agent OS")
    if local:
        st.info("Local Qdrant + BGE. Questions and retrieved excerpts go to Groq.")
    st.markdown("---")
    st.info(f"Memory ID: {st.session_state.session_id[:8]}")
    
    if st.button("Clear History & Memory", width="stretch", type="primary"):
        logfire.warn(f"Memory Wipe Triggered for session: {st.session_state.session_id}")
        st.session_state.messages = []
        st.session_state.session_id = str(uuid.uuid4())
        st.rerun()

# --- MAIN CHAT ---
st.title("Enterprise Agentic Assistant")


def render_message(message):
    avatar = AI_AVATAR if message["role"] == "assistant" else USER_AVATAR
    with st.chat_message(message["role"], avatar=avatar):
        render_content(message)


def render_content(message):
    st.markdown(message["content"])
    sources = message.get("sources", [])
    if sources:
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
    base_url = os.getenv("BACKEND_URL", "http://localhost:8000")
    payload = {"q": prompt, "thread_id": st.session_state.session_id}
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


for message in st.session_state.messages:
    render_message(message)

if prompt := st.chat_input("Ask about your documentation..."):
    user_message = {"role": "user", "content": prompt}
    st.session_state.messages.append(user_message)
    render_message(user_message)

    with st.chat_message("assistant", avatar=AI_AVATAR):
        placeholder = st.empty()
        status = placeholder.status("Starting...", expanded=True)
        try:
            with logfire.span("Calling RAG backend"):
                data = request_answer(prompt, status)
        except (requests.RequestException, ValueError):
            status.update(label="Could not load the answer. Please try again.", state="error")
            st.stop()

        placeholder.empty()
        if data.get("status") == "error":
            st.error(data["answer"])
        else:
            reply = {"role": "assistant", "content": data["answer"], "sources": data.get("sources", [])}
            st.session_state.messages.append(reply)
            render_content(reply)
