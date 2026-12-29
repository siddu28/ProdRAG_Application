import requests
import streamlit as st

from workspace_api import api, base_url, headers

state = st.session_state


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
        if not state.files:
            st.caption("No published uploads yet.")
        for name, count in state.files.items():
            st.text(f"{name} · {count} chunks indexed")
        return
    names = list(dict.fromkeys(row["filename"] for row in rows))
    selected = st.selectbox("Document", names)
    for row in rows:
        if row["filename"] != selected:
            continue
        number, status = row["version_number"], row["status"]
        with st.container(border=True):
            details, controls = st.columns([3, 1], vertical_alignment="center")
            with details:
                st.markdown(f"**Version {number}** · {status.title()}")
                st.caption(f"{row['source']} · {row['chunks']} chunks")
            if status not in ("pending", "superseded"):
                continue
            action = "Publish" if status == "pending" else "Restore"
            if not controls.button(f"{action} v{number}", key="publish-" + row["version_id"], width="stretch"):
                continue
            try:
                with st.spinner("Verifying document and search indexes..."):
                    response = requests.post(f"{base_url}/documents/versions/{row['version_id']}/publish",
                                             headers=headers(), params={"current": row["current_id"]}, timeout=300)
                if response.ok:
                    st.rerun()
                st.error(response.json().get("detail", "Could not publish this version."))
            except (requests.RequestException, ValueError):
                st.error("Refresh to check which version is active.")


st.title("Documents")
st.caption("Your uploads are available across your chats and stay on this account when you delete a conversation.")
with st.container(border=True):
    files = st.file_uploader("Upload documents", type=["pdf", "txt", "md", "csv", "html", "htm", "docx", "pptx"],
                             accept_multiple_files=True, key=f"files-{state.username}")
    if st.button("Process Documents", type="primary", disabled=not files):
        process_documents(files)
    review_uploads(files)

st.subheader("Manage document versions")
st.caption("Publishing or restoring switches search to the selected version.")
document_versions()
st.divider()
st.caption("Groq receives questions and relevant passages. Logfire records processing stages and file metadata.")
