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


def api(path, method="get", data=None):
    try:
        r = requests.request(method, base_url + path, headers=headers(), json=data, timeout=40)
        if r.status_code == 401:
            state.clear()
            state.checked_cookie = True
            st.rerun()
        if r.status_code == 422:
            st.error("Check your memory entry. Use a plain name or up to 500 characters of text.")
            st.stop()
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
                ticket = requests.post(base_url + "/auth/ticket", timeout=10, headers={
                    "Authorization": "Bearer " + response.json()["token"]})
                ticket.raise_for_status()
                # The only dynamic script input is a server-generated one-time code.
                code = ticket.json()["ticket"]
                st.info("Opening your workspace...")
                st.html(f"""<script>
                fetch("http://" + location.hostname + ":8000/auth/browser", {{
                    method: "POST", credentials: "include",
                    body: new URLSearchParams({{ticket: {json.dumps(code)}}})
                }}).then(r => {{
                    if (!r.ok) throw Error();
                    location.reload();
                }}).catch(() => alert("Unable to restore sign-in. Please retry."));
                </script>""", unsafe_allow_javascript=True)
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
        # Keep blank drafts out of PostgreSQL until the first submission.
        state.thread = "new"
    else:
        state.thread = str(uuid.uuid4())
        state.chats[state.thread] = []


if local:
    if not state.get("checked_cookie"):
        state.checked_cookie = True
        state.token = st.context.cookies.get("rag_session")
    if not state.get("token"):
        sign_in()
        st.stop()
    library = api("/conversations")
    state.username = library["username"]
    titles = {c["id"]: c["title"] for c in library["chats"]}
    state.files = {d["filename"]: d["chunks"] for d in library["files"]}
    if state.get("thread") != "new" and state.get("thread") not in titles:
        requested = st.query_params.get("chat")
        state.thread = requested if requested == "new" or requested in titles else next(iter(titles), "new")
    if st.query_params.get("chat") != state.thread:
        st.query_params["chat"] = state.thread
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


def process_documents(files, choice=None):
    reviews = state.setdefault("upload_reviews", {})
    for file in files:
        if file.size > 10 * 1024 * 1024:
            st.error(f"{file.name} exceeds 10 MB.")
            continue
        with st.spinner(f"Checking {file.name}..."):
            try:
                r = requests.post(f"{base_url}/documents", headers=headers(),
                                  params={"choice": choice},
                                  files={"file": (file.name, file.getvalue())}, timeout=300)
                data = r.json()
                reviews.pop(file.file_id, None)
                if r.ok:
                    name = data["name"]
                    if data.get("action") == "duplicate":
                        location = data.get("status", "indexed")
                        reason = "Same normalized text" if data.get("match") == "normalized" else "Identical file"
                        st.info(f"{reason} as {name} (v{data['version']}, {location}). Skipped indexing.")
                    elif data.get("staged"):
                        st.success(f"Saved v{data['version']} of {name} for review. Search still uses the indexed version.")
                    else:
                        state.files[name] = data["chunks"]
                        st.success(f"Indexed {name}.")
                elif r.status_code == 409 and isinstance(data.get("detail"), dict):
                    reviews[file.file_id] = data["detail"]["matches"]
                else:
                    st.error(data.get("detail", "Indexing failed."))
            except (requests.RequestException, ValueError):
                st.error("Could not index the file. Check the backend and retry.")


def review_uploads(files):
    for file in files:
        matches = state.get("upload_reviews", {}).get(file.file_id)
        if not matches:
            continue
        st.warning(f"Is {file.name} a revision of an existing document?")
        for match in matches:
            st.caption(f"{match['name']} · {match['reason']} · cosine {match['similarity']:.3f}")
            if st.button(f"Save revision of {match['name']}", key=file.file_id + match["target"]):
                process_documents([file], match["target"])
                break
        else:
            if st.button("Index separately", key="separate-" + file.file_id):
                process_documents([file], "separate")


def document_versions():
    rows = api("/documents/versions")
    if not rows:
        st.caption("No published uploads yet.")
        return
    for row in rows:
        number, status = row["version_number"], row["status"]
        st.text(f"{row['filename']} · v{number} · {status}")
        st.caption(f"Source file {row['source']} · {row['chunks']} chunks")
        if status not in ("pending", "superseded"):
            continue
        action = "Publish" if status == "pending" else "Restore"
        if st.button(f"{action} v{number}", key="publish-" + row["version_id"]):
            try:
                with st.spinner("Verifying document and search indexes..."):
                    response = requests.post(f"{base_url}/documents/versions/{row['version_id']}/publish",
                                             headers=headers(), params={"current": row["current_id"]}, timeout=300)
                if response.ok:
                    st.rerun()
                st.error(response.json().get("detail", "Could not publish this version."))
            except (requests.RequestException, ValueError):
                st.error("Refresh to check which version is active.")


def manage_memories():
    st.subheader("Manage memories")
    enabled = st.toggle("Save memories automatically", value=library["auto_memory"],
                        key="auto-" + state.username)
    if enabled != library["auto_memory"]:
        api("/memories/automatic", "put", {"enabled": enabled})
        st.rerun()
    st.caption("Automatically save clear introductions, preferences, work roles and confirmed experiences. "
               "Reported outcomes and decisions are reviewed in the background. Reopen this panel to refresh. "
               "Turning this off keeps existing memories and manual saving available.")
    st.caption("Saved across your chats. Forgetting an item removes it from account memory. "
               "Original conversations keep their own history.")
    with st.form("add_memory", clear_on_submit=True):
        kind = st.selectbox("Type", ["name", "preference", "fact"])
        body = st.text_input("What should I remember?", max_chars=500)
        if st.form_submit_button("Save memory") and body.strip():
            api("/memories", "post", {"kind": kind, "body": body})
            st.rerun()
    for item in memories:
        key = item["id"]
        with st.container(border=True):
            st.caption(item["kind"].title() + (" · Automatically saved" if item["automatic"] else ""))
            if item["kind"] == "episode":
                st.text(item["body"])
            else:
                value = st.text_area("Saved text", item["body"], key="value-" + key,
                                     max_chars=500, label_visibility="collapsed")
                if st.button("Update", key="update-" + key, disabled=value == item["body"] or not value.strip()):
                    api("/memories/" + key, "put", {"kind": item["kind"], "body": value})
                    st.rerun()
            if st.button("Forget", key="forget-" + key):
                api("/memories/" + key, "delete")
                st.rerun()


memories = api("/memories") if local else []
with st.sidebar:
    if local:
        st.text(state.username)
        if library.get("active_session_count", 1) > 1:
            with st.expander(f"{library['active_session_count']} active sessions"):
                st.caption("Keep this login and sign out all other sessions for this account.")
                if st.button("Sign out other sessions", width="stretch"):
                    api("/auth/logout-others", "post")
                    st.rerun()
        if st.button("Sign out", icon=":material/logout:", width="stretch"):
            api("/auth/logout", "post")
            state.clear()
            state.checked_cookie = True
            st.query_params.clear()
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
    if st.button("Delete this conversation", icon=":material/delete:", width="stretch",
                 disabled=state.thread == "new"):
        delete_chat()
        st.rerun()
    inspect_history = local and st.toggle("View stored messages", key="inspect_history")
    show_memories = local and st.toggle("Manage memories")
    if local:
        st.divider()
        st.subheader("Knowledge Base")
        files = st.file_uploader("Upload documents", type=["pdf", "txt", "md", "csv", "html", "htm", "docx", "pptx"],
                                 accept_multiple_files=True, key=f"files-{state.username}")
        if st.button("Process Documents", type="primary", width="stretch", disabled=not files):
            process_documents(files)
        review_uploads(files)
        if st.toggle("Manage document versions"):
            st.caption("Publishing or restoring switches search to the selected version.")
            document_versions()
        for name, count in state.files.items():
            st.caption(f"{name} / {count} chunks indexed")
        st.caption("The sample library is ready. Uploads apply to all chats in your account and stay on local disk after chat deletion.")
        st.caption("Groq receives questions and relevant passages. Logfire records processing stages and file metadata.")


if show_memories:
    manage_memories()
    st.stop()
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
        if message.get("status") in {"Account memory", "Assistant guidance", "Blocked by guardrails.", "Conversation history"}:
            label = message["status"]
        if not cache and sources and any("combining ranks with RRF" in step for step in message.get("steps", [])):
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
    if local and message["role"] == "assistant" and "id" in message:
        if message.get("automatic"):
            st.caption("Automatically saved · " + ", ".join(message["automatic"]) + " · Manage memories")
        suggestion = message.get("suggestion")
        if suggestion and not any(m["body"] == suggestion["body"] for m in memories):
            st.caption("Remember across chats? " + suggestion["body"])
            if st.button("Save to memory", key=f"approve-{message['id']}"):
                api("/memories", "post", suggestion)
                st.rerun()
        if sources and not cache:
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


for message in messages:
    render_message(message)

if prompt := st.chat_input("Ask about your documentation..."):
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
