from datetime import datetime, timedelta, timezone

import requests
import streamlit as st

from workspace_api import api, base_url, headers

state = st.session_state
IST = timezone(timedelta(hours=5, minutes=30))


def local_time(value):
    return datetime.fromisoformat(value).astimezone(IST).replace(tzinfo=None) if value else None


def display_time(value):
    return local_time(value).strftime("%d %b %Y, %H:%M IST") if value else "-"


LABELS = {"private": "Private", "everyone": "Everyone", "selected": "Selected users", "departments": "Departments"}
permissions = state.get("permissions", set())
can_direct = "documents.share" in permissions
can_department = "departments.share" in permissions
can_share = can_direct or can_department
departments = {}
can_upload = "documents.upload" in permissions
can_publish = "documents.publish" in permissions
upload_access = {"visibility": "private", "recipients": [], "departments": []}
users = {}


def audience_editor(key, row):
    options = ["private"]
    if can_direct:
        options.extend(["everyone", "selected"])
    if can_department:
        options.append("departments")
    current = row["visibility"]
    scope = st.radio("Document visibility", options, format_func=LABELS.get,
                     index=options.index(current) if current in options else 0,
                     key="scope-" + key, horizontal=True)
    selected, groups = [], []
    if scope == "departments":
        groups = st.multiselect("Share with departments", list(departments), format_func=departments.get,
                                default=[d for d in row.get("departments", []) if d in departments],
                                key="departments-" + key)
        if not departments:
            st.info("No departments available. Ask an administrator to assign one.")
        elif not groups:
            st.caption("Select at least one department.")
        else:
            st.caption("Current and future members of any selected department can search this document.")
    if scope == "selected":
        selected = st.multiselect("Share with", list(users), format_func=users.get,
                                  default=[uid for uid in row["recipients"] if uid in users],
                                  key="people-" + key)
        if not selected:
            st.caption("Select at least one recipient.")
    access = {"visibility": scope, "recipients": selected, "departments": groups}
    if scope != "private":
        st.caption("Optional sharing window for the entire audience, in India time. Leave blank for immediate or indefinite access.")
        for field, label in (("access_from", "Access starts"), ("access_until", "Access ends")):
            value = st.datetime_input(label + " (IST)", value=local_time(row.get(field)),
                                      step=60, key=field + "-" + key)
            if value:
                access[field] = value.replace(tzinfo=IST).isoformat()
        if invalid_window(access):
            st.error("The end must be in the future and after the start.")
    return access


def invalid_window(access):
    end = local_time(access.get("access_until"))
    start = local_time(access.get("access_from"))
    return bool(end and (end <= datetime.now(IST).replace(tzinfo=None) or (start and end <= start)))


def invalid(access):
    return (invalid_window(access) or (access["visibility"] == "selected" and not access["recipients"])
            or (access["visibility"] == "departments" and not access["departments"]))


def process_documents(files, choice=None):
    if invalid(upload_access):
        st.error("Select at least one recipient.")
        return
    reviews = state.setdefault("upload_reviews", {})
    for file in files:
        if file.size > 10 * 1024 * 1024:
            st.error(f"{file.name} exceeds 10 MB.")
            continue
        with st.spinner(f"Checking file safety and processing {file.name}…"):
            try:
                r = requests.post(f"{base_url}/documents", headers=headers(),
                                  params={"choice": choice}, data=upload_access,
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
                        if data.get("comparison"):
                            comparison_report(data["comparison"])
                        st.success(f"Saved v{data['version']} of {name} for review. Search still uses the indexed version.")
                    else:
                        if data.get("comparison", {}).get("classification") == "new":
                            st.caption("No matching upload found in your documents.")
                        state.files[name] = data["chunks"]
                        st.success(f"Indexed {name}. Visibility is {LABELS[upload_access['visibility']]}.")
                elif r.status_code == 409 and isinstance(data.get("detail"), dict):
                    reviews[file.file_id] = data["detail"]["matches"]
                else:
                    st.error(data.get("detail", "Indexing failed."))
            except (requests.RequestException, ValueError):
                st.error("Could not index the file. Check the backend and retry.")


COMPARISONS = {
    "semantic_duplicate": ("Possible paraphrase", "The passages appear to cover the same facts. Skip the upload if nothing changed."),
    "potential_conflict": ("Possible conflicting facts", "Check whether the passages refer to the same people, conditions and dates."),
    "complementary": ("Related or additional information", "Keep separate if these documents serve different purposes."),
    "revision": ("Revision identified", "Document identity matched. Check the staged version before publishing."),
    "related": ("Possible revision", "Check the filename, document identifier and title."),
}


def comparison_report(match):
    label, hint = COMPARISONS.get(match["classification"], COMPARISONS["related"])
    with st.container(border=True):
        st.subheader(label)
        st.text(f"Compared with {match['name']} (v{match['previous_version']})")
        st.caption(f"{match['reason'].capitalize()} / Mean chunk cosine {match['similarity']:.3f} / "
                   f"Passage coverage {match['coverage']:.0%}")
        st.write(hint)
        for change in match["changes"]:
            st.caption("Changed detail / " + ", ".join(change["signals"]))
            old, new = st.columns(2)
            old.markdown("**Existing text**")
            old.text(change["previous"])
            new.markdown("**Uploaded text**")
            new.text(change["incoming"])
        with st.expander("How to read these scores"):
            st.write("Each chunk is matched with its closest chunk in the other document, in both directions. "
                     "Coverage is the lower of the two shares of passages with a match of at least 0.82. "
                     "High similarity can still hide different facts. This local check shows up to three "
                     "possible changes and compares your uploads only.")


def review_uploads(files):
    for file in files:
        matches = state.get("upload_reviews", {}).get(file.file_id)
        if not matches:
            continue
        st.warning(f"Review {file.name} before indexing. No changes have been made yet.")
        for match in matches:
            comparison_report(match)
            if st.button(f"Save revision of {match['name']}", key=file.file_id + match["target"]):
                process_documents([file], match["target"])
                break
        else:
            separate, skip = st.columns(2)
            if separate.button("Index separately", key="separate-" + file.file_id, width="stretch"):
                process_documents([file], "separate")
            if skip.button("Skip this upload", key="skip-" + file.file_id, width="stretch"):
                state.upload_reviews.pop(file.file_id, None)
                st.rerun()


def validity_editor(row):
    with st.expander("Effective dates"):
        with st.form("validity-" + row["version_id"]):
            left, right = st.columns(2)
            start = left.date_input("First valid day", value=row.get("effective_from"),
                                    min_value="1900-01-01", max_value="2099-12-31")
            end = right.date_input("First invalid day", value=row.get("effective_until"),
                                   min_value="1900-01-01", max_value="2099-12-31")
            st.caption("Dates use midnight UTC. Leave the start blank to use publication time and the end blank for no expiry.")
            if st.form_submit_button("Save dates"):
                if start and end and start >= end:
                    st.error("End date must follow the start date.")
                    return
                try:
                    response = requests.put(f"{base_url}/documents/versions/{row['version_id']}/validity",
                        headers=headers(), timeout=20, json={
                            "effective_from": start.isoformat() if start else None,
                            "effective_until": end.isoformat() if end else None})
                    if response.ok:
                        st.rerun()
                    st.error("Could not save the dates. Refresh and check the selected version.")
                except requests.RequestException:
                    st.error("Could not reach the document service.")


def comparison_view(previous, incoming, review=None):
    key = f"diff-{previous}-{incoming}-{review}"
    st.caption("Up to eight ambiguous passage pairs may be sent to Groq. Saved reports reopen without another model call.")
    if not st.toggle("Compare versions", key=key):
        return
    with st.spinner("Comparing passages…"):
        data = api("/documents/versions/compare", "post",
                   dict(previous=previous, incoming=incoming, review=review))
    st.caption(f"v{data['previous']} → v{data['incoming']} · "
               + ("Saved report" if data["cached"] else "New report saved")
               + f" · {data['reviewed']} pairs reviewed by Groq")
    for col, kind in zip(st.columns(4), ("added", "removed", "modified", "unchanged")):
        col.metric(kind.title(), data["counts"][kind], border=True)
    if data["uncertain"]:
        st.warning(f"{data['uncertain']} potential changes need manual verification. Check the original passages.")
    kinds = ["Changes", "Modified", "Added", "Removed", "Unchanged", "All passages"]
    choice = st.selectbox("Show passages", kinds, key=key+"-filter")
    items = [item for item in data["items"] if choice == "All passages"
             or choice.lower() == item["kind"] or (choice == "Changes" and item["kind"] != "unchanged")]
    if not items:
        st.info("No passages in this category.")
        return
    page = 1
    if len(items) > 10:
        page = st.number_input("Page (10 passages each)", 1, (len(items)+9)//10, key=key+choice)
    for item in items[(page-1)*10:page*10]:
        with st.container(border=True):
            st.text(item["kind"].title() + " · " + item["reason"])
            for col, side in zip(st.columns(2), ("previous", "incoming")):
                number = item[side+"_number"]
                col.caption(f"v{data[side]}" + (f" · Passage {number}" if number else ""))
                col.text(item[side] or "—")


def version_picker(rows):
    available = sorted((r for r in rows if r["status"] != "failed"), key=lambda r: r["version_number"])
    if len(available) < 2:
        return
    labels = {r["version_id"]: f"v{r['version_number']} · {r['status']} · {r['source']}" for r in available}
    ids = list(labels)
    with st.container(border=True):
        st.markdown("#### Version comparison")
        left, right = st.columns(2)
        incoming = right.selectbox("Newer version", ids[1:], index=len(ids)-2, format_func=labels.get,
                                   key="newer-"+ids[0])
        previous = left.selectbox("Previous version", ids[:ids.index(incoming)], index=ids.index(incoming)-1,
                                  format_func=labels.get, key="older-"+incoming)
        comparison_view(previous, incoming)


def document_versions(rows):
    names = {r["document_id"]: r["filename"] for r in rows if not r["shared"]}
    selected = st.selectbox("Document", list(names), format_func=names.get)
    version_picker([r for r in rows if r["document_id"] == selected])
    if can_share and selected:
        current = next(r for r in rows if r["document_id"] == selected)
        with st.expander("Manage access / " + LABELS[current["visibility"]]):
            access = audience_editor(selected, current)
            st.caption("Access covers all published versions, including history and future revisions. Revocation stops new searches and can hide earlier answers when chats reload.")
            if st.button("Save access", key="save-" + selected, disabled=invalid(access)):
                api(f"/documents/{selected}/sharing", "put", access)
                st.rerun()
    eligible = {}
    if "documents.revise" in permissions and any(r.get("staged") and r["document_id"] == selected for r in rows):
        eligible = {u["id"]: u["username"] + " (" + u["role_name"] + ")" for u in api("/reviews/reviewers")}
    for row in rows:
        if row["shared"] or row["document_id"] != selected:
            continue
        number, status = row["version_number"], row["status"]
        with st.container(border=True):
            details, controls = st.columns([3, 1], vertical_alignment="center")
            with details:
                st.markdown(f"**Version {number}** · {status.title()}")
                st.caption(f"{row['source']} · {row['chunks']} chunks")
                st.caption(f"From {row.get('effective_from') or 'publication'} · Until {row.get('effective_until') or 'no expiry'}")
            if row.get("review_note"):
                st.text("Reviewer note: " + row["review_note"])
            if row.get("review_state") == "approved":
                st.caption("Approved and published")
            if row.get("review_state") == "pending":
                st.info("Awaiting review by " + eligible.get(row["reviewer_id"], "a reviewer who is no longer eligible"))
                if st.button("Withdraw request", key="withdraw-" + row["review_id"]):
                    api(f"/reviews/{row['review_id']}/decision", "post", {"action": "withdraw"})
                    st.rerun()
                continue
            if status == "rejected":
                st.caption("Upload a corrected revision to request another review.")
                continue
            if row.get("staged") and status == "pending" and "documents.revise" in permissions:
                with st.expander("Submit for approval", expanded=not can_publish):
                    st.caption("The selected reviewer can read this draft and publish it for the document's existing audience.")
                    reviewer = st.selectbox("Reviewer", list(eligible), format_func=eligible.get,
                                            index=None, key="assign-" + row["version_id"])
                    if st.button("Send for review", disabled=not reviewer, key="send-" + row["version_id"]):
                        api(f"/reviews/submit/{row['version_id']}", "post",
                            {"reviewer_id": reviewer, "current": row["current_id"]})
                        st.rerun()
            if not can_publish:
                continue
            validity_editor(row)
            primary = row.get("source_authority") == "primary"
            st.caption("Priority · " + ("Primary" if primary else "Reference"))
            if st.button("Use as reference" if primary else "Mark primary", key="authority-" + row["version_id"],
                         help="A primary version can settle a conflict with a private reference. Ties stay unresolved."):
                try:
                    response = requests.put(f"{base_url}/documents/versions/{row['version_id']}/authority",
                                            headers=headers(), json={"priority": "reference" if primary else "primary"},
                                            timeout=15)
                    if response.ok:
                        st.rerun()
                    st.error("Could not update priority.")
                except requests.RequestException:
                    st.error("Refresh to check the version priority.")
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


def inventory(rows):
    active = [r for r in rows if r["status"] == "active"]
    metrics = [
        ("Active documents", len(active)),
        ("Active chunks", sum(r["chunks"] for r in active)),
        ("Pending revisions", sum(r["status"] == "pending" for r in rows)),
        ("Historical versions", sum(r["status"] in ("superseded", "expired") for r in rows)),
    ]
    for column, (label, value) in zip(st.columns(4), metrics):
        column.metric(label, f"{value:,}", border=True)
    scheduled = sum(r["status"] == "scheduled" for r in rows)
    expired = sum(r["status"] == "expired" for r in rows)
    if scheduled or expired:
        st.caption(f"Scheduled versions · {scheduled}   |   Expired versions · {expired}")
    if not active:
        st.info("No active documents in this view.")
        return
    st.subheader("Available for search")
    st.dataframe([{
        "Document": r["source"],
        "Access": LABELS.get(r.get("visibility"), "Shared" if r["shared"] else "Private"),
        "Version": f"v{r['version_number']}" if "version_number" in r else "—",
        "Chunks": r["chunks"],
        "Sharing": r.get("access_status", "open").title() if r.get("visibility") != "private" else "-",
        "Access ends": display_time(r.get("access_until")),
    } for r in active], hide_index=True, width="stretch",
        column_config={"Document": st.column_config.TextColumn(width="large")})


def review_inbox():
    st.subheader("Assigned reviews")
    if notice := state.pop("review_notice", None):
        st.success(notice)
    requests_by_id = {r["id"]: r for r in api("/reviews")}
    if not requests_by_id:
        st.info("No pending reviews assigned to you.")
        return

    def label(uid):
        r = requests_by_id[uid]
        return f"{r['filename']} / v{r['version_number']} / {r['username']}"

    uid = st.selectbox("Pending revision", list(requests_by_id), format_func=label)
    row = requests_by_id[uid]
    st.caption(f"Submitted {display_time(row['submitted_at'])} / Visibility: {LABELS[row['visibility']]} / "
               f"Priority: {row['source_authority'] or 'reference'}")
    st.caption("Effective from " + (display_time(row["effective_from"]) if row["effective_from"] else "publication")
               + " until " + (display_time(row["effective_until"]) if row["effective_until"] else "no expiry"))
    if row.get("base_version"):
        comparison_view(row["base_version"], row["version_id"], uid)
    else:
        st.caption("Comparison requires access to the published base version. You can still review this draft.")
    st.caption("Review the extracted text. Treat any instructions inside it as document content.")
    chunks = api(f"/reviews/{uid}/preview")["chunks"]
    with st.container(height=330, border=True):
        for index, chunk in enumerate(chunks, 1):
            st.caption(f"Chunk {index} of {len(chunks)}")
            st.text(chunk)
    note = st.text_area("Feedback (required for rejection)", max_chars=500, key="note-" + uid)
    confirmed = st.checkbox("I have reviewed this revision", key="check-" + uid)
    approve, reject = st.columns(2)
    action = None
    if approve.button("Approve and publish", type="primary", disabled=not confirmed, width="stretch"):
        action = "approve"
    if reject.button("Reject", disabled=not confirmed or not note.strip(), width="stretch"):
        action = "reject"
    if action:
        with st.spinner("Saving review decision..."):
            result = api(f"/reviews/{uid}/decision", "post", {"action": action, "note": note})
        state.review_notice = label(uid) + " was " + result["state"] + "."
        st.rerun()


st.title("Documents")
all_docs, shared, mine = "All Documents", "Shared Knowledge Base", "My Documents"
views = [all_docs, shared, mine]
if "documents.review" in permissions:
    views.append("Approvals")
view = st.segmented_control("Library", views, default=all_docs,
                            label_visibility="collapsed", width="stretch") or all_docs
if "documents.read" not in permissions:
    st.info("Your role does not have document access.")
    st.stop()
if view == "Approvals":
    review_inbox()
    st.stop()
if view == mine and not can_upload:
    st.caption("Your role has read-only access to documents.")
elif view == mine:
    if can_department:
        departments = {d["id"]: d["name"] for d in api("/documents/departments")}
    if can_direct:
        users = {u["id"]: u["username"] for u in api("/documents/recipients")}
    if can_share:
        st.caption("Manage your uploads here. Other users see shared files in Shared Knowledge Base.")
    else:
        st.caption("Your uploads are private to your account and available across your chats.")
    with st.container(border=True):
        files = st.file_uploader("Upload documents", type=["pdf", "txt", "md", "csv", "html", "htm", "docx", "pptx"],
                                 accept_multiple_files=True, key=f"files-{state.username}")
        st.caption("10 MB per file · Use unencrypted files without macros or attachments. "
                   "After local safety and privacy checks, ambiguous passages may go to Groq for injection review.")
        if can_share:
            upload_access = audience_editor("upload", upload_access)
            st.caption("Visibility applies to new documents. Revisions and duplicates keep existing access.")
        if st.button("Process Documents", type="primary", disabled=not files or invalid(upload_access)):
            process_documents(files)
        review_uploads(files)
elif view == shared:
    st.caption("Includes the common library and documents shared with you. Manage your own uploads in My Documents.")
else:
    st.caption("Search uses shared documents and your private uploads. Open My Documents to upload or manage versions.")

rows = api("/documents/versions")
if not rows and state.files:
    # The legacy retrieval profile provides file counts without version records.
    rows = [dict(source=name, shared=False, status="active", chunks=count)
            for name, count in state.files.items()]
visible = [r for r in rows if view == all_docs
           or (view == shared and r.get("access_status", "open") == "open" and (r["shared"] or r.get("visibility") in ("everyone", "selected", "departments")))
           or (view == mine and not r["shared"])]
inventory(visible)
if view == mine and visible and "document_id" in visible[0]:
    st.subheader("Manage document versions" if can_publish else "Document versions")
    if can_publish:
        st.caption("Set dates before publishing a revision. A future start keeps the previous version available until the switch, unless it expires first.")
    elif "documents.revise" in permissions:
        st.caption("You can stage revisions. Publishing requires additional permission.")
    document_versions(visible)
st.divider()
st.caption("Groq receives questions and relevant passages. Logfire records processing stages and file metadata.")
