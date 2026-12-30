"""Read-only audit browser. All filtering and cursor paging run in PostgreSQL."""
from datetime import datetime, time, timedelta, timezone
from urllib.parse import urlencode

import streamlit as st

from workspace_api import api

IST = timezone(timedelta(hours=5, minutes=30))


def render_audit():
    st.subheader("Security events")
    st.caption("Times are in IST. A denied event can include an unavailable resource. "
               "Hidden answers and experiences are counted in event details.")
    options = api("/admin/audit?limit=1")
    users = {u["id"]: u["username"] for u in options["actors"]}
    a, b, c, d, e = st.columns([2, 2, 1.5, 1.5, 1.5])
    actor = a.selectbox("Account", ["", *users], format_func=lambda uid: users.get(uid, "All accounts"))
    action = b.selectbox("Action", ["", *options["actions"]], format_func=lambda v: v or "All actions")
    outcome = c.selectbox("Outcome", ["", "allowed", "denied", "error"],
                          format_func=lambda v: v.title() if v else "All outcomes")
    start = d.date_input("From", value=None)
    end = e.date_input("Through", value=None)
    if start and end and start > end:
        st.warning("The end date must be on or after the start date.")
        return
    params = {k:v for k,v in dict(actor=actor, action=action, outcome=outcome).items() if v}
    if start:
        params["since"] = datetime.combine(start, time.min, IST).isoformat()
    if end:
        params["until"] = datetime.combine(end + timedelta(days=1), time.min, IST).isoformat()
    state = st.session_state
    if state.get("audit_filters") != params:
        state.audit_filters = params.copy()
        state.audit_cursors = []
    cursors = state.audit_cursors
    if cursors:
        params["before"] = cursors[-1]
    page = api("/admin/audit?" + urlencode(params))
    rows = page["events"]
    left, center, right = st.columns([1, 4, 1], vertical_alignment="center")
    if left.button("Newer", disabled=not cursors, width="stretch"):
        cursors.pop()
        st.rerun()
    center.caption(f"Page {len(cursors)+1} / {len(rows)} events / Newest first")
    if right.button("Older", disabled=not page["more"], width="stretch"):
        cursors.append(rows[-1]["id"])
        st.rerun()
    if st.button("Refresh latest"):
        state.audit_cursors = []
        st.rerun()
    if not rows:
        st.info("No events match these filters.")
        return
    st.dataframe([{
        "ID": row["id"],
        "Time (IST)": datetime.fromisoformat(row["created_at"]).astimezone(IST).strftime("%Y-%m-%d %H:%M:%S"),
        "Account": row["username"] or "Unknown",
        "Action": row["action"], "Outcome": row["outcome"], "HTTP": row["http_status"],
        "Resource": row["resource_id"] or "-",
    } for row in rows], hide_index=True, width="stretch")
    lookup = {r["id"]:r for r in rows}
    selected = st.selectbox("Inspect event", list(lookup),
                            format_func=lambda n: f"#{n} / {lookup[n]['action']} / {lookup[n]['username'] or 'Unknown'}")
    st.json(lookup[selected], expanded=True)
