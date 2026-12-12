"""Loopback-only Streamlit frontend for the synthetic delivery workflow."""
import json
import os
import sys
from datetime import date
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.drafts import RECIPIENTS, generate
from backend.main import (
    ACTIONS, BOOL_FIELDS, CHECKLIST, EXCEPTIONS, FIELD_LABELS, REASONS, REQUIRED,
    ROLES, STATUSES, Store, blockers, checklist_result, eligible,
)

DRAFT_ACTIONS = {
    "Generate Summary": "summary", "Draft Customer Message": "customer",
    "Draft Internal Note": "internal", "Suggest Next Action": "next_action",
    "Convert Response to Comment": "response",
}


@st.cache_resource
def open_store(path):
    store = Store(path)
    store.seed()
    return store


def save(action, *args, message="Saved."):
    try:
        action(*args)
    except (ValueError, PermissionError) as error:
        st.error(str(error))
    else:
        st.session_state["notice"] = message
        st.rerun()


def case_form(actor, case=None):
    details = case["details"] if case else {}
    context = (actor, case["case_id"], case["revision"]) if case else (actor, "new")
    with st.form(f"case-details-{context}"):
        values = {}
        for field, label in FIELD_LABELS.items():
            if field in REQUIRED:
                label += " *"
            if field in BOOL_FIELDS:
                value = st.checkbox(label, value=details.get(field, False))
            elif field in ("owner", "failure_reason"):
                options = (actor,) if field == "owner" and actor == "Support" else (
                    tuple(ROLES) if field == "owner" else REASONS
                )
                index = options.index(details[field]) if field in details else None
                value = st.selectbox(label, options, index=index)
            elif field == "attempt_date":
                value = st.date_input(label, date.fromisoformat(details[field]) if field in details else date.today())
            elif field in ("courier_remarks", "delivery_address", "response"):
                value = st.text_area(label, details.get(field, ""), max_chars=1500)
            else:
                value = st.text_input(label, details.get(field, ""), max_chars=250)
            values[field] = value
        st.caption("Supply a phone number or email for customer contact. Use synthetic values.")
        return values if st.form_submit_button("Save details" if case else "Create Case") else None


def dashboard(cases):
    st.subheader("Case Dashboard")
    statuses = st.multiselect("Filter by status", STATUSES)
    term = st.text_input("Search by case ID, order number or customer").casefold().strip()
    matching = [
        case for case in cases if (not statuses or case["status"] in statuses) and term in " ".join(
            (case["case_id"], case["details"]["order_number"], case["details"]["customer_name"])
        ).casefold()
    ]
    if not matching:
        st.info("No cases match these filters.")
        return None
    page = st.number_input("Case page", min_value=1, max_value=(len(matching) + 24) // 25)
    shown = matching[(page - 1) * 25: page * 25]
    st.dataframe([{
        "Case ID": case["case_id"], "Order": case["details"]["order_number"],
        "Customer": case["details"]["customer_name"], "Status": case["status"],
        "Failure Reason": case["details"]["failure_reason"], "Owner": case["details"]["owner"],
        "Created": case["created_at"],
    } for case in shown], hide_index=True)
    case_id = st.selectbox("Open case", [case["case_id"] for case in shown])
    return next(case for case in shown if case["case_id"] == case_id)


def workflow_tab(store, case, actor, args, editable, reattempts):
    operational = editable and actor in ("Analyst", "Coordinator")
    st.subheader("Reattempt Checklist")
    with st.form("checklist"):
        checks = [item for item in CHECKLIST if st.checkbox(
            item, value=item in case["checklist"], disabled=not operational
        )]
        if st.form_submit_button("Save Checklist", disabled=not operational):
            save(store.save_checklist, *args, checks)
    st.write(f"Checklist result: {checklist_result(case)}")
    st.subheader("Exceptions")
    flags = blockers(case)
    if not flags:
        if case["details"]["failure_reason"] == REASONS[7]:
            message = "Route this case to the warehouse."
        elif eligible(case):
            message = "No active exceptions — case is eligible for reattempt."
        else:
            message = "No active exceptions. Complete the checklist before scheduling."
        st.info(message)
    for key in flags:
        st.warning(EXCEPTIONS[key])
        if key in case["acknowledged"]:
            st.caption("Acknowledged. This blocker still requires resolution.")
        elif editable and st.button(f"Acknowledge {EXCEPTIONS[key]}", key=f"flag-{key}"):
            save(store.acknowledge, *args, key)

    st.subheader("Reattempts")
    if reattempts:
        st.dataframe(reattempts, hide_index=True)
    current = case["status"]
    if current == "Reattempt Scheduled":
        complete, cancel = st.columns(2)
        if complete.button("Complete reattempt", disabled=not operational):
            save(store.finish_reattempt, *args, True)
        if cancel.button("Cancel reattempt", disabled=not operational):
            save(store.finish_reattempt, *args, False)
    elif operational:
        with st.form("schedule"):
            owner = st.selectbox("Reattempt owner", tuple(ROLES), index=2)
            due = st.date_input("Reattempt date", min_value=date.today())
            allowed = current in STATUSES[:3] + ("Reattempt Completed",) and eligible(case)
            if st.form_submit_button(
                "Schedule Reattempt", disabled=not allowed, help="Requires all five checks and no active exceptions."
            ):
                save(store.schedule, *args, owner, due)
    if editable and current != "Reattempt Scheduled":
        options = [status for status in STATUSES if status not in (
            current, "New", "Reattempt Scheduled", "Reattempt Completed"
        )]
        if actor == "Support" or (case["details"]["failure_reason"] != REASONS[7] and "limit" not in flags):
            if "Returned to Warehouse" in options:
                options.remove("Returned to Warehouse")
        if current not in ("Resolved", "Returned to Warehouse"):
            options.remove("Closed")
        with st.form("status"):
            status = st.selectbox("New status", options, index=None, placeholder=current)
            comment = st.text_input("Status comment", max_chars=500)
            if st.form_submit_button("Update Status"):
                save(store.transition, *args, status, comment)


def tasks_tab(store, tasks, args, editable):
    for task in tasks:
        with st.expander(f"{task['priority']} · {task['description']}"):
            st.write(f"{task['owner']} · {task['action']} · due {task['due']}")
            if task["resolution"]:
                st.write(f"Completed: {task['resolution']}")
            else:
                if task["due"] < date.today().isoformat():
                    st.error("Overdue")
                if editable:
                    with st.form(f"complete-task-{task['id']}"):
                        note = st.text_input("Resolution note", max_chars=500)
                        if st.form_submit_button("Complete task"):
                            save(store.complete_task, *args, task["id"], note)
    if editable:
        with st.form("task"):
            description = st.text_area("Task description", max_chars=500)
            priority = st.selectbox("Priority", ("High", "Medium", "Low"), index=1)
            owner = st.selectbox("Task owner", tuple(ROLES))
            due = st.date_input("Task due date", min_value=date.today())
            action = st.selectbox("Required action", ACTIONS)
            if st.form_submit_button("Create Follow-Up Task"):
                save(store.add_task, *args, description, priority, owner, due, action)


def drafts_tab(store, case, args, editable):
    if not editable:
        st.info("Saved drafts are available in the audit trail.")
        return
    recipient = st.selectbox("Internal note recipient", RECIPIENTS)
    draft_key = tuple(args)
    text_key = f"draft-text-{draft_key}"
    for label, kind in DRAFT_ACTIONS.items():
        if kind == "response" and not case["details"]["response"]:
            continue
        if st.button(label):
            st.session_state["draft"] = (draft_key, generate(case, kind, recipient if kind == "internal" else ""))
            st.session_state[text_key] = st.session_state["draft"][1].text
    current = st.session_state.get("draft")
    if current and current[0] == draft_key:
        draft = current[1]
        st.caption(draft.source)
        text = st.text_area("Review or edit draft", key=text_key, max_chars=8000)
        st.caption("AI-generated content — please review before saving" if draft.source == "Local model"
                   else "Review this template draft before saving.")
        with st.expander("Copy draft"):
            st.code(text, language=None, wrap_lines=True)
        if st.button("Save to Audit Trail"):
            save(store.save_draft, *args, draft, text)


def audit_tab(events):
    types = st.multiselect("Action type", sorted({event["event"] for event in events}))
    keyword = st.text_input("Search audit trail", max_chars=100).casefold()
    ascending = st.selectbox("Sort by", ("Newest first", "Oldest first")) == "Oldest first"
    dates = st.date_input("Date range (optional)", value=())
    events = [
        event for event in events if (not types or event["event"] in types)
        and keyword in (event["detail"] + " " + event["event"] + " " + event["actor"]).casefold()
        and (len(dates) != 2 or dates[0].isoformat() <= event["occurred_at"][:10] <= dates[1].isoformat())
    ]
    if not events:
        st.info("No audit entries found for the selected filters.")
        return
    if ascending:
        events.reverse()
    page = st.number_input("Audit page", min_value=1, max_value=(len(events) + 49) // 50)
    st.caption(f"{len(events)} entries")
    for event in events[(page - 1) * 50: page * 50]:
        with st.expander(f"{event['event']} · {event['actor']} · {event['occurred_at']}"):
            st.caption(event["role"])
            st.json(json.loads(event["detail"]))


def main():
    st.set_page_config(page_title="Delivery Failure Coordination", layout="wide")
    st.title("Delivery Failure Coordination")
    st.caption("Local hackathon demo · synthetic data only")
    store = open_store(os.environ.get("DELIVERY_DB", str(ROOT / "delivery.sqlite3")))
    actor = st.sidebar.selectbox("Demo role", tuple(ROLES), format_func=ROLES.get)
    views = ("Case Dashboard", "New Case") if actor != "Coordinator" else ("Case Dashboard",)
    screen = st.sidebar.radio("View", views)
    notice = st.session_state.pop("notice", None)
    if notice:
        st.success(notice)
    if screen == "New Case":
        st.subheader("New Case")
        values = case_form(actor)
        if values is not None:
            try:
                case_id = store.create(actor, values)
            except (ValueError, PermissionError) as error:
                st.error(str(error))
            else:
                st.success(f"Created {case_id}. Open it from the Case Dashboard.")
        return
    case = dashboard(store.list_cases(actor))
    if case is None:
        return
    st.subheader(f"{case['case_id']} · {case['status']}")
    args = (actor, case["case_id"], case["revision"])
    tasks, reattempts, events = store.related(actor, case["case_id"])
    editable = case["status"] != "Closed"
    details, workflow, followup, ai, audit = st.tabs(
        ("Case details", "Checklist and reattempt", "Follow-up tasks", "AI drafts", "Audit trail")
    )
    with details:
        if editable:
            values = case_form(actor, case)
            if values is not None:
                save(store.edit, *args, values)
        else:
            st.json(case["details"])
    with workflow:
        workflow_tab(store, case, actor, args, editable, reattempts)
    with followup:
        tasks_tab(store, tasks, args, editable)
    with ai:
        drafts_tab(store, case, args, editable)
    with audit:
        audit_tab(events)


if __name__ == "__main__":
    main()
