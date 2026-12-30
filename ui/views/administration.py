from datetime import datetime

import streamlit as st

from workspace_api import api

permissions = st.session_state.get("permissions", set())
if not {"users.manage", "audit.read"} & permissions:
    st.error("Administrator access required.")
    st.stop()

labels = {
    "chat.ask": "Ask questions",
    "documents.read": "Search accessible documents",
    "documents.upload": "Upload private documents",
    "documents.revise": "Stage revisions",
    "documents.review": "Review assigned document revisions",
    "documents.publish": "Publish, restore and change dates or priority",
    "documents.share": "Share own documents with everyone or selected users",
    "departments.share": "Share documents with authorized departments",
    "audit.read": "Inspect security audit events",
    "users.manage": "Manage accounts and sessions",
}



def refresh(message):
    st.session_state.admin_notice = message
    st.rerun()


st.title("Administration")
if "audit.read" in permissions:
    if "users.manage" not in permissions or st.segmented_control(
            "Section", ["Users", "Audit log"], default="Users", width="stretch") == "Audit log":
        from audit_log import render_audit
        render_audit()
        st.stop()
if notice := st.session_state.pop("admin_notice", None):
    st.success(notice)
data = api("/admin/users")
accounts = data["accounts"]
roles = {r["name"]: r["permissions"] for r in data["roles"]}
active_count = sum(a["is_active"] for a in accounts)
for col, (label, count) in zip(st.columns(4), [
        ("Accounts", len(accounts)), ("Active accounts", active_count),
        ("Disabled accounts", len(accounts) - active_count),
        ("Active sessions", sum(a["session_count"] for a in accounts))]):
    col.metric(label, count, border=True)

departments = {d["id"]: d["name"] for d in data.get("departments", [])}
with st.expander(f"Departments ({len(departments)})"):
    if departments:
        st.dataframe([{"Department": name,
                       "Members": sum(uid in a["departments"] for a in accounts)}
                      for uid, name in departments.items()], hide_index=True, width="stretch")
    with st.form("create-department", clear_on_submit=True):
        new_name = st.text_input("New department", max_chars=64)
        if st.form_submit_button("Create department"):
            if new_name.strip():
                created = api("/admin/departments", "post", {"name": new_name})
                refresh(f"Created {created['name']}. Assign members below.")
            else:
                st.error("Enter a department name.")

st.subheader("User directory")
search, filter_role, filter_dept, reload_col = st.columns([3, 2, 2, 1], vertical_alignment="bottom")
query = search.text_input("Find a user", placeholder="Search by username").strip().casefold()
scope = filter_role.selectbox("Filter by role", ["All roles", *roles], format_func=str.title)
dept = filter_dept.selectbox("Filter by department", ["", *departments],
                             format_func=lambda uid: departments.get(uid, "All departments"))
reload_col.button("Refresh", width="stretch")
matches = {a["id"]: a for a in accounts if query in a["username"].casefold()
           and scope in ("All roles", a["role_name"]) and (not dept or dept in a["departments"])}
if not matches:
    st.info("No matching accounts. Try a different username or role.")
    st.stop()
st.dataframe([{"Username": a["username"], "Role": a["role_name"].title(),
               "Departments": ", ".join(departments[d] for d in a.get("departments", [])) or "-",
               "Status": "Active" if a["is_active"] else "Disabled",
               "Sessions": a["session_count"], "Created": a["created_at"][:10]}
              for a in matches.values()], hide_index=True, width="stretch", height="auto")
target = st.selectbox("Inspect account", list(matches),
                      format_func=lambda uid: matches[uid]["username"])
account = matches[target]
own = target == data["self_id"]
name = account["username"]
path = f"/admin/users/{target}"
old_role, was_active = account["role_name"], account["is_active"]
old_groups = account.get("departments", [])
key = f"{target}-{old_role}-{was_active}-" + "-".join(old_groups)
left, right = st.columns(2)
with left.container(border=True):
    st.subheader("Account access")
    if own:
        st.caption("You cannot change your own role or disable yourself.")
    role = st.selectbox("Role", list(roles), index=list(roles).index(old_role),
                        format_func=str.title, disabled=own, key="role-" + key)
    enabled = st.toggle("Account active", value=was_active, disabled=own, key="active-" + key)
    groups = st.multiselect("Department membership", list(departments), default=old_groups,
                            format_func=departments.get, disabled=own, key="groups-" + key)
    changed = (role, enabled) != (old_role, was_active) or set(groups) != set(old_groups)
    if changed and not own:
        st.warning("Saving signs this user out on all devices. Disabling an account preserves its data and suspends its outgoing shares.")
        if enabled and "users.manage" in roles[role]:
            st.warning("This grants access to manage other users and their sessions.")
        confirm = st.checkbox(f"Confirm changes for {name}", key=f"confirm-{key}-{role}-{enabled}-{groups}")
        if st.button("Save changes", type="primary", disabled=not confirm):
            result = api(path, "put", dict(role_name=role, is_active=enabled,
                                           previous_role=old_role, previous_active=was_active,
                                           departments=groups, previous_departments=old_groups))
            refresh(f"Updated {name}. Sessions revoked: {result['revoked']}.")
    else:
        st.caption("Role changes take effect after the user signs in again.")
with right.container(border=True):
    st.subheader("Permission preview" if changed else "Effective permissions")
    if not enabled:
        st.info("Disabled accounts cannot sign in or use their permissions.")
    else:
        for permission in roles[role]:
            st.write(labels.get(permission, permission))
        if "departments.share" in roles[role]:
            allowed = "All departments" if "documents.share" in roles[role] else (
                ", ".join(departments[d] for d in groups) or "No assigned departments")
            st.caption("May share with " + allowed)
        st.caption("Document changes are limited to files owned by this account.")


st.subheader("Active sessions")
sessions = api(path + "/sessions")
if not sessions:
    st.caption("No active sessions.")
elif own:
    st.caption("Use your sidebar account menu to sign out on this device or other devices.")
else:
    for session in sessions:
        sid = session["session_id"]
        expiry = datetime.fromisoformat(session["expires_at"]).astimezone()
        info, action = st.columns([4, 1], vertical_alignment="center")
        info.write(f"Session {sid[:8]} / Expires {expiry:%d %b %Y, %H:%M %z}")
        if action.button("Sign out", key="end-" + sid, width="stretch"):
            api(path + "/sessions?session_id=" + sid, "delete")
            refresh("Session ended or already expired.")
    if len(sessions) > 1:
        confirm_all = st.checkbox(f"Sign out {name} on every device", key="all-" + target)
        if st.button("End all sessions", disabled=not confirm_all):
            result = api(path + "/sessions", "delete")
            refresh(f"Sessions revoked: {result['revoked']}.")
