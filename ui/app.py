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


def headers():
    return {"Authorization": "Bearer " + state.token} if local else {}


def api(path, method="get"):
    try:
        r = requests.request(method, base_url + path, headers=headers(), timeout=20)
        if r.status_code == 401:
            state.clear()
            st.rerun()
        r.raise_for_status()
        return r.json()
    except requests.RequestException:
        st.error("Could not reach your saved conversations. Please retry.")
        st.stop()


def sign_in():
    st.title("Enterprise RAG")
    st.caption("Your documents and conversations are saved to your local account.")
    mode = st.segmented_control("Account", ["Sign in", "Create account"], default="Sign in",
                                selection_mode="single", label_visibility="collapsed") or "Sign in"
    creating = mode == "Create account"
    with st.form("credentials", clear_on_submit=True):
        username = st.text_input("Username", max_chars=48)
        password = st.text_input("Password", type="password", max_chars=256)
        if creating:
            confirm = st.text_input("Confirm password", type="password", max_chars=256)
            st.caption("Use 3-48 letters, numbers, dots, underscores or hyphens for your username. "
                       "Choose a password with at least 12 characters.")
        submitted = st.form_submit_button(mode, type="primary", width="stretch")
    if submitted:
        if creating and password != confirm:
            st.error("Passwords do not match.")
            return
        try:
            action = "register" if creating else "login"
            response = requests.post(f"{base_url}/auth/{action}",
                                     json={"username": username.strip(), "password": password}, timeout=15)
            if response.ok:
                state.token = response.json()["token"]
                state.username = response.json()["username"]
                st.rerun()
            elif response.status_code == 409:
                st.error("Username already taken.")
            elif creating:
                st.error("Check the username format and password length.")
            else:
                st.error("Check your username and password.")
        except requests.RequestException:
            st.error("Unable to reach the sign-in service.")


def new_chat():
    if local:
        state.thread = api("/conversations", "post")["id"]
    else:
        state.thread = str(uuid.uuid4())
        state.chats[state.thread] = []


if local:
    if not state.get("token"):
        sign_in()
        st.stop()
    library = api("/conversations")
    titles = {c["id"]: c["title"] for c in library["chats"]}
    state.files = {d["filename"]: d["chunks"] for d in library["files"]}
    if not titles:
        new_chat()
        titles[state.thread] = "New chat"
    if state.get("thread") not in titles:
        state.thread = next(iter(titles))
else:
    if "chats" not in state:
        state.chats = {}
        new_chat()
    titles = {k: v[0]["content"] if v else "New chat" for k, v in reversed(state.chats.items())}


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


def process_documents(files):
    for file in files:
        if file.size > 10 * 1024 * 1024:
            st.error(f"{file.name} exceeds 10 MB.")
            continue
        with st.spinner(f"Indexing {file.name}..."):
            try:
                r = requests.post(f"{base_url}/documents", headers=headers(),
                                  files={"file": (file.name, file.getvalue())}, timeout=300)
                if r.ok:
                    state.files[file.name] = r.json()["chunks"]
                else:
                    st.error(r.json().get("detail", "Indexing failed."))
            except (requests.RequestException, ValueError):
                st.error("Could not index the file. Check the backend and retry.")


with st.sidebar:
    if local:
        st.text(state.username)
        if st.button("Sign out", icon=":material/logout:", width="stretch"):
            api("/auth/logout", "post")
            state.clear()
            st.rerun()
        st.divider()
    st.subheader("Conversations")
    if st.button("New conversation", icon=":material/add:", width="stretch"):
        new_chat()
        st.rerun()
    for thread, title in titles.items():
        if st.button(title[:52] + ("..." if len(title) > 52 else ""), key=thread,
                     type="primary" if thread == state.thread else "secondary", width="stretch"):
            state.thread = thread
            st.rerun()
    if st.button("Delete this conversation", icon=":material/delete:", width="stretch"):
        delete_chat()
        st.rerun()
    inspect_history = local and st.toggle("View stored messages", key="inspect_history")
    if local:
        st.divider()
        st.subheader("Knowledge Base")
        files = st.file_uploader("Upload documents", type=["pdf", "txt", "md", "csv", "html", "htm", "docx", "pptx"],
                                 accept_multiple_files=True, key=f"files-{state.username}")
        if st.button("Process Documents", type="primary", width="stretch", disabled=not files):
            process_documents(files)
        for name, count in state.files.items():
            st.caption(f"{name} / {count} chunks indexed")
        st.caption("The sample library is ready. Uploads apply to all chats in your account and stay on local disk after chat deletion.")
        st.caption("Groq receives questions and relevant passages. Logfire records processing stages and file metadata.")


messages = api(f"/conversations/{state.thread}") if local else state.chats[state.thread]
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
            if message.get("trace_id"):
                st.caption("Logfire trace ID")
                st.code(message["trace_id"], language=None)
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
            if not local:
                messages.append({"role": "assistant", "content": data["answer"], **data})
            st.rerun()
