import streamlit as st

from workspace_api import api

state = st.session_state

st.title("Manage memories")
enabled = st.toggle("Save memories automatically", value=state.auto_memory,
                    key="auto-" + state.username)
if enabled != state.auto_memory:
    api("/memories/automatic", "put", {"enabled": enabled})
    st.rerun()
st.caption("Automatically save clear introductions, preferences, work roles and confirmed experiences. "
           "Reported outcomes and decisions are reviewed in the background. "
           "Turning this off keeps existing memories and manual saving available.")
st.caption("Saved across your chats. Forgetting an item removes it from account memory. "
           "Document experiences are hidden when their evidence changes. Ask again for current information.")
with st.form("add_memory", clear_on_submit=True):
    kind = st.selectbox("Type", ["name", "preference", "fact"])
    body = st.text_input("What should I remember?", max_chars=500)
    if st.form_submit_button("Save memory") and body.strip():
        api("/memories", "post", {"kind": kind, "body": body})
        st.rerun()
st.subheader("Saved memories")
memories = api("/memories")
if not memories:
    st.caption("No memories saved yet.")
for item in memories:
    key = item["id"]
    with st.container(border=True):
        st.caption(item["kind"].title() + (" · Automatically saved" if item["automatic"] else ""))
        if item["kind"] == "episode":
            if item.get("historical"):
                st.caption("Historical answer · excluded from current document answers. Ask again for fresh evidence.")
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
