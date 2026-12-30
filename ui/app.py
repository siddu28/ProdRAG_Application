import json
import uuid

import requests
import streamlit as st

from workspace_api import api, base_url, local

st.set_page_config(page_title="Enterprise RAG", page_icon=":material/forum:", layout="centered")
state = st.session_state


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


chat = st.Page("views/chat.py", title="Chat", icon=":material/forum:", default=True)
pages = [chat]
if local:
    pages.extend([
        st.Page("views/documents.py", title="Documents", icon=":material/folder_open:", url_path="documents"),
        st.Page("views/memories.py", title="Memories", icon=":material/psychology:", url_path="memories"),
        st.Page("views/evaluation.py", title="Evaluation", icon=":material/monitoring:", url_path="evaluation"),
    ])

if local:
    if not state.get("checked_cookie"):
        state.checked_cookie = True
        state.token = st.context.cookies.get("rag_session")
    if not state.get("token"):
        sign_in()
        st.stop()
    library = api("/conversations")
    state.username = library["username"]
    state.role_name = library.get("role_name", "member")
    state.departments = library.get("departments", [])
    state.permissions = set(library.get("permissions", []))
    titles = {c["id"]: c["title"] for c in library["chats"]}
    state.files = {d["filename"]: d["chunks"] for d in library.get("files", [])}
    state.auto_memory = library["auto_memory"]
    if state.get("thread") != "new" and state.get("thread") not in titles:
        requested = st.query_params.get("chat")
        state.thread = requested if requested == "new" or requested in titles else next(iter(titles), "new")
    if st.query_params.get("chat") != state.thread:
        st.query_params["chat"] = state.thread
else:
    if "chats" not in state:
        state.chats = {}
        state.thread = str(uuid.uuid4())
        state.chats[state.thread] = []
    titles = {k: v[0]["content"] if v else "New chat" for k, v in reversed(state.chats.items())}


if local and {"users.manage", "audit.read"} & state.permissions:
    pages.append(st.Page("views/administration.py", title="Administration",
                         icon=":material/admin_panel_settings:", url_path="administration"))
page = st.navigation(pages, position="hidden")
if page.url_path in ("evaluation", "administration"):
    st.set_page_config(page_title=page.title + " | Enterprise RAG", layout="wide")

state.titles = titles
if local:
    with st.sidebar:
        with st.expander(state.username + " · " + state.role_name.title(), icon=":material/account_circle:"):
            if state.departments:
                st.caption("Departments: " + ", ".join(state.departments))
            if library.get("active_session_count", 1) > 1:
                st.caption(f"{library['active_session_count']} active sessions")
                if st.button("Sign out other sessions", width="stretch"):
                    api("/auth/logout-others", "post")
                    st.rerun()
            if st.button("Sign out", icon=":material/logout:", width="stretch"):
                api("/auth/logout", "post")
                state.clear()
                state.checked_cookie = True
                st.query_params.clear()
                st.rerun()
        for destination in pages:
            st.page_link(destination, width="stretch", query_params={"chat": state.thread})
        st.divider()

page.run()
