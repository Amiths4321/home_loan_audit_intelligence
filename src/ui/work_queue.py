"""Work-queue screen for workflow tasks (Streamlit).

Reads and writes go through src.workflow.task_service and src.workflow.tasks, the
same code the API uses. The screen does not hold its own rules.

Demo role names map to permissions the same way the API does (DEMO_ROLE_MAP in
src/api/main.py). Only roles with REVIEW_FINDING can create, reassign or escalate.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

import psycopg
import streamlit as st

from src.security import demo_auth
from src.security.demo_roles import owner_check_from_users, principal_for
from src.security.rbac import Permission, has_permission, is_within_scope
from src.workflow import task_service as svc
from src.workflow import tasks as rules

_log = logging.getLogger("heron.workflow")

_SLA_LABEL = {"OVERDUE": "Overdue", "DUE_SOON": "Due within 24h", "ON_TRACK": "On track",
              "NO_DUE_DATE": "No due date", "CLOSED": "Closed"}


def _principal(user: dict):
    return principal_for(str(user.get("username") or ""), user.get("roles", []))


def _can_change(user: dict) -> bool:
    p = _principal(user)
    return p is not None and has_permission(p, Permission.REVIEW_FINDING)


def _owner_check():
    return owner_check_from_users(demo_auth.load_users())


def _scope_for(user: dict):
    p = _principal(user)
    if p is None:
        return None
    return lambda b, r, z: is_within_scope(p, branch_id=b, region_id=r, zone_id=z)


def _raw(db):
    return db.connection().connection.dbapi_connection


def _read_queue(session_factory, owner: str, include_closed: bool, viewer: str, scope) -> list[dict]:
    with session_factory() as db:
        items = svc.list_queue(_raw(db), owner_id=owner, now=datetime.now(timezone.utc),
                               include_closed=include_closed, viewer_id=viewer, scope=scope)
        db.rollback()
    return items


def _write(session_factory, action) -> tuple[bool, str]:
    """Run one change in its own transaction. Returns (ok, message)."""
    with session_factory() as db:
        try:
            result = action(_raw(db))
            db.commit()
            return True, result if isinstance(result, str) else "Saved."
        except rules.WorkflowRuleError as exc:
            db.rollback()
            return False, str(exc)
        except svc.TaskAccessDenied as exc:
            db.rollback()
            return False, str(exc)
        except psycopg.errors.ForeignKeyViolation:
            db.rollback()
            return False, "No audit case with that ID exists."
        except psycopg.errors.CheckViolation:
            db.rollback()
            return False, "The change breaks a workflow rule."
        except Exception:  # noqa: BLE001
            db.rollback()
            _log.exception("Work-queue write failed")
            return False, "The change could not be saved. Try again."


def render_work_queue(session_factory, user: dict) -> None:
    """Queue for the signed-in user, with overdue work first."""
    actor = str(user.get("username") or "").strip()
    if not actor:
        st.info("The work queue needs a signed-in user name.")
        return
    can_change = _can_change(user)

    st.subheader("Work queue")
    st.caption("Tasks assigned to you, overdue first. Due dates and escalation are recorded in the audit trail.")

    owner = actor
    if can_change:
        owner = st.text_input("Owner queue", value=actor, key="wq_owner",
                              help="Change to view another owner's queue.").strip() or actor
    include_closed = st.checkbox("Show closed tasks", value=False, key="wq_closed")

    try:
        items = _read_queue(session_factory, owner, include_closed, actor, _scope_for(user))
    except Exception:  # noqa: BLE001
        st.error("The work queue could not be loaded from the database.")
        return

    counts = {k: sum(1 for t in items if t["sla_state"] == k) for k in _SLA_LABEL}
    cols = st.columns(4)
    cols[0].metric("Overdue", counts["OVERDUE"])
    cols[1].metric("Due within 24h", counts["DUE_SOON"])
    cols[2].metric("On track", counts["ON_TRACK"])
    cols[3].metric("Escalated", sum(1 for t in items if t["escalation_level"] > 0))

    if items:
        import pandas as pd

        by_status = pd.Series([t["status"] for t in items]).value_counts().rename("Tasks")
        st.caption("Tasks by status")
        st.bar_chart(by_status, horizontal=True)

    if not items:
        st.info(f"No open tasks for {owner}.")
    else:
        rows = [{
            "Status": _SLA_LABEL[t["sla_state"]],
            "Case": t["audit_case_id"],
            "Stage": t["stage"],
            "Owner": t["owner_id"],
            "Task state": t["status"],
            "Escalation level": t["escalation_level"],
            "Due": t["due_at"].strftime("%Y-%m-%d %H:%M UTC") if t["due_at"] else "-",
            "Task ID": t["task_id"],
        } for t in items]
        st.dataframe(rows, width="stretch", hide_index=True)

    if not can_change:
        reason = "Only auditors, checkers and administrators can change tasks."
        st.markdown("**Task actions**")
        cols = st.columns(4)
        for col, label, key in zip(cols, ["Create task", "Reassign", "Escalate", "Mark done"],
                                   ["wq_dis_create", "wq_dis_reassign", "wq_dis_escalate", "wq_dis_done"]):
            col.button(label, disabled=True, help=reason, key=key)
        return

    _render_actions(session_factory, actor, items, _scope_for(user))


def _render_actions(session_factory, actor: str, items: list[dict], scope) -> None:
    st.divider()
    st.markdown("**Create a task**")
    with st.form("wq_create", clear_on_submit=True):
        c1, c2 = st.columns(2)
        case_id = c1.text_input("Audit case ID", key="wq_case")
        stage = c2.text_input("Stage", key="wq_stage", placeholder="e.g. Sanction review")
        owner = c1.text_input("Responsible owner", key="wq_new_owner")
        due_date = c2.date_input("Due date", value=None, key="wq_due")
        submitted = st.form_submit_button("Create task")
    if submitted:
        due = None
        if due_date is not None:
            due = datetime(due_date.year, due_date.month, due_date.day, 23, 59, tzinfo=timezone.utc)
        if not case_id.strip() or not stage.strip():
            st.error("Audit case ID and stage are required.")
        else:
            ok, msg = _write(session_factory, lambda c: svc.create_task(
                c, case_id=case_id.strip(), stage=stage.strip(), owner_id=owner,
                actor_id=actor, scope=scope, owner_check=_owner_check(), due_at=due))
            (st.success("Task created.") if ok else st.error(msg))

    if not items:
        return
    st.markdown("**Act on a task**")
    labels = {t["task_id"]: f'{_SLA_LABEL[t["sla_state"]]} · {t["audit_case_id"]} · {t["stage"]} · {t["owner_id"]}'
              for t in items}
    task_id = st.selectbox("Task", options=list(labels), format_func=lambda k: labels[k], key="wq_task")
    selected = next(t for t in items if t["task_id"] == task_id)
    if selected["status"] in rules.CLOSED_STATES:
        st.caption("This task is closed and cannot be changed.")
        return

    if st.button("Mark done", key="wq_done"):
        ok, msg = _write(session_factory, lambda c: svc.close_task(
            c, task_id=task_id, actor_id=actor, scope=scope) or "Task marked done.")
        (st.success(msg) if ok else st.error(msg))

    r1, r2 = st.columns(2)
    with r1.form("wq_reassign", clear_on_submit=True):
        new_owner = st.text_input("Reassign to", key="wq_reassign_to")
        reason = st.text_input("Reason", key="wq_reassign_reason")
        if st.form_submit_button("Reassign"):
            ok, msg = _write(session_factory, lambda c: svc.reassign_task(
                c, task_id=task_id, new_owner=new_owner, actor_id=actor, reason=reason, scope=scope,
                owner_check=_owner_check())
                or "Task reassigned.")
            (st.success(msg) if ok else st.error(msg))
    with r2.form("wq_escalate", clear_on_submit=True):
        target = st.text_input("Escalate to", key="wq_escalate_to")
        reason2 = st.text_input("Reason for escalation", key="wq_escalate_reason")
        if st.form_submit_button("Escalate"):
            def _escalate(c):
                level = svc.escalate_task(c, task_id=task_id, escalated_to=target, actor_id=actor,
                                          reason=reason2, scope=scope, owner_check=_owner_check())
                return f"Task escalated to level {level}."

            ok, msg = _write(session_factory, _escalate)
            (st.success(msg) if ok else st.error(msg))
