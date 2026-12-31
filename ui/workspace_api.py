"""Shared Streamlit client. Authentication always comes from this browser session."""
import os
from pathlib import Path

import requests
import streamlit as st
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[1] / ".env")
local = os.getenv("LOCAL_RAG", "false").lower() == "true"
base_url = os.getenv("BACKEND_URL", "http://127.0.0.1:8000").rstrip("/")


def headers():
    return {"Authorization": "Bearer " + st.session_state.token} if local else {}


def api(path, method="get", data=None):
    try:
        r = requests.request(method, base_url + path, headers=headers(), json=data,
                             timeout=300 if path.endswith(("/decision", "/compare")) else 40)
        if r.status_code == 401:
            st.session_state.clear()
            st.session_state.checked_cookie = True
            st.rerun()
        if path.startswith(("/admin/", "/reviews", "/documents/", "/memories/episodes/")) and r.status_code in (403, 404, 409, 422, 503):
            detail = r.json().get("detail")
            st.error(detail if isinstance(detail, str) else "Invalid settings. Refresh and try again.")
            st.stop()
        if r.status_code == 422:
            st.error("Check your memory entry. Use a plain name or up to 500 characters of text.")
            st.stop()
        r.raise_for_status()
        return r.json()
    except requests.RequestException:
        st.error("Could not reach your workspace. Please retry.")
        st.stop()
