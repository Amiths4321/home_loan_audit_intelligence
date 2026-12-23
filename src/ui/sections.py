"""Screens for the two navigation sections that had no content (Stage 1).

Both are deliberately honest about their state: the risk section reports that no
thresholds are configured and no alerts are stored (Stage 4 work), and the
administration section is read-only.
"""
from __future__ import annotations

import streamlit as st

from src.ui import nav


_THRESHOLD_FILE = "config/risk_thresholds.json"


def _load_risk_thresholds() -> dict:
    """Thresholds from config/risk_thresholds.json. A missing or unreadable file means none are set."""
    import json
    from pathlib import Path

    path = Path(__file__).resolve().parents[2] / _THRESHOLD_FILE
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in raw.items() if not k.startswith("_") and isinstance(v, (int, float))}


def _missing_inputs(scan_report, required) -> dict:
    present = []
    if scan_report is not None and "Document type" in getattr(scan_report, "columns", []):
        present = [str(t) for t in scan_report["Document type"]]
    return {"required_types": list(required or []), "present_types": present}


def render_risk_monitoring(*, scan_report, extraction, required, case_id, session_factory, actor, can_override) -> None:
    from src.risk import engine, store

    st.subheader("Risk monitoring")
    st.caption("Rule-based indicators. A result is stored with its inputs; an override needs a written reason.")

    config = _load_risk_thresholds()  # indicators with no threshold in this file report "not configured"
    if not case_id:
        from src.ui.empty_state import show_no_case

        show_no_case()
        return
    if scan_report is None:
        # Without a scan, "documents absent" would be false; do not evaluate or save anything.
        from src.ui.empty_state import show_not_scanned

        show_not_scanned()
        return
    inputs = {"required_types": list(required or []),
              "present_types": _missing_inputs(scan_report, required)["present_types"]}
    from src.risk.inputs import mismatch_inputs

    results = [engine.missing_documents(inputs, config)]
    mismatch = mismatch_inputs(extraction)
    if mismatch:
        results += [engine.value_mismatch(item, config) for item in mismatch]
    else:
        results.append(engine.value_mismatch({}, config))
    results += [engine.income_discrepancy({}, config), engine.affordability_ratio({}, config)]
    st.dataframe([{"Indicator": r.code, "Configured": r.configured, "Triggered": r.triggered,
                   "Explanation": r.explanation} for r in results],
                 width="stretch", hide_index=True)

    if st.button("Evaluate and save for this case", key=f"risk_eval_{case_id}"):
        try:
            with session_factory() as db:
                store.save_assessments(db.connection().connection.dbapi_connection, case_id, results)
                db.commit()
            st.success("Assessments saved.")
        except Exception:  # noqa: BLE001
            st.error("Assessments could not be saved.")

    try:
        with session_factory() as db:
            alerts = store.open_alerts(db.connection().connection.dbapi_connection, case_id)
            db.rollback()
    except Exception:  # noqa: BLE001
        st.error("Alerts could not be loaded.")
        return
    st.markdown("**Open alerts**")
    if not alerts:
        st.info("No open alerts for this case.")
        return
    st.dataframe(alerts, width="stretch", hide_index=True)
    if not can_override:
        st.button("Record override", disabled=True, key=f"risk_dis_override_{case_id}",
                  help="Only auditors and administrators can override an alert, and a written reason is always required.")
        return
    with st.form(f"risk_override_{case_id}", clear_on_submit=True):
        choice = st.selectbox("Alert", options=[a["assessment_id"] for a in alerts],
                              format_func=lambda k: next(a["indicator_code"] for a in alerts if a["assessment_id"] == k))
        reason = st.text_input("Reason for override (required)")
        if st.form_submit_button("Record override"):
            try:
                with session_factory() as db:
                    store.record_override(db.connection().connection.dbapi_connection, choice, actor, reason)
                    db.commit()
                st.success("Override recorded.")
            except ValueError as exc:
                st.error(str(exc))
            except Exception:  # noqa: BLE001
                st.error("Override could not be recorded.")


def render_administration(role_names) -> None:
    st.subheader("Administration")
    st.caption("Read-only. Changes to roles, thresholds and workflow stages need an administrator and an approval.")
    st.markdown("**Section access by normalised role**")
    rows = []
    for section in nav.SECTIONS:
        rows.append({
            "Section": section.title,
            **{role: ("Yes" if role in section.roles else "No") for role in ("admin", "auditor", "maker", "checker", "viewer")},
        })
    st.dataframe(rows, width="stretch", hide_index=True)
    shown = ", ".join(sorted(nav.normalise_roles(role_names))) or "none"
    st.caption(f"Your normalised roles: {shown}")
    st.markdown("**Settings status**")
    st.dataframe([
        {"Setting": "Risk thresholds", "Status": "Not configured"},
        {"Setting": "Workflow stages and SLA targets", "Status": "Default demo values; not yet configurable"},
        {"Setting": "Demo user store", "Status": "Local demo users only"},
    ], width="stretch", hide_index=True)


def render_maker_checker_queue(*, session_factory, user: dict) -> None:
    """Read-only lists of findings awaiting a maker's response or a checker's decision.
    Actions stay in the Audit findings section; this screen only shows what is waiting."""
    from src.findings import service as fsvc
    from src.findings.access import actor_from_principal
    from src.findings.queue import classify
    from src.security.demo_roles import principal_for

    st.subheader("Maker-checker queue")
    principal = principal_for(str(user.get("username") or ""), user.get("roles", []))
    if principal is None:
        st.info("Your role has no findings access in this demo, so there is no queue to show.")
        return
    try:
        with session_factory() as db:
            views = fsvc.list_findings(db, actor_from_principal(principal), limit=500)
            db.rollback()
    except Exception:  # noqa: BLE001
        st.error("The maker-checker queue could not be loaded.")
        return
    queues = classify(views)
    waiting_response, waiting_decision = st.tabs(
        [f"Awaiting response ({len(queues.awaiting_response)})",
         f"Awaiting decision ({len(queues.awaiting_decision)})"])

    def _rows(items):
        return [{"Finding": v.finding.finding_id, "Case": v.finding.audit_case_id,
                 "Rule": v.finding.rule_id, "Severity": v.finding.severity,
                 "Status": v.finding.status, "Raised by": v.finding.created_by_id}
                for v in items]

    with waiting_response:
        if queues.awaiting_response:
            st.dataframe(_rows(queues.awaiting_response), width="stretch", hide_index=True)
        else:
            st.info("No findings are waiting for a maker's response.")
    with waiting_decision:
        if queues.awaiting_decision:
            st.dataframe(_rows(queues.awaiting_decision), width="stretch", hide_index=True)
        else:
            st.info("No findings are waiting for a checker's decision.")


def _load_security_thresholds() -> dict:
    """Thresholds from config/security_thresholds.json; a missing file means none are set."""
    import json
    from pathlib import Path

    path = Path(__file__).resolve().parents[2] / "config" / "security_thresholds.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def render_identity_alerts(*, session_factory, user: dict) -> None:
    """Failed-login alert, role-change history and reviewer decisions on security events."""
    from src.security import monitoring, security_events as se

    st.subheader("Failed sign-in alert, role changes and reviews")
    cfg = _load_security_thresholds()
    threshold = cfg.get("failed_login_threshold")
    window = cfg.get("failed_login_window_minutes")
    if not isinstance(threshold, int) or not isinstance(window, int):
        st.info("No failed sign-in threshold is configured, so no alert is evaluated.")
    else:
        st.caption(f"Alert when one user has {threshold} failed sign-ins within {window} minutes.")

    try:
        with session_factory() as db:
            conn = db.connection().connection.dbapi_connection
            events = _login_event_rows(conn)
            changes = se.role_changes(conn)
            open_events = se.open_security_events(conn)
            db.rollback()
    except Exception:  # noqa: BLE001
        st.error("Security data could not be loaded.")
        return

    if isinstance(threshold, int) and isinstance(window, int):
        bursts = monitoring.failed_login_bursts(events, threshold=threshold, window_minutes=window)
        if bursts:
            st.error("Alert: " + "; ".join(f"{b['actor']} had {b['count']} failed sign-ins" for b in bursts))
            st.dataframe([{"User": b["actor"], "Failures in window": b["count"],
                           "First": b["first"], "Last": b["last"]} for b in bursts],
                         width="stretch", hide_index=True)
        else:
            st.success("No user has reached the failed sign-in threshold.")

    st.markdown("**Role-change history**")
    if changes:
        st.dataframe([{"When": c["created_at"], "Changed by": c["actor_id"], "User": c["target"],
                       "From": ", ".join(c["details"].get("from", [])), "To": ", ".join(c["details"].get("to", []))}
                      for c in changes], width="stretch", hide_index=True)
    else:
        st.info("No role changes recorded.")

    st.markdown("**Security events waiting for review**")
    if not open_events:
        st.info("No security events are waiting for review.")
        return
    st.dataframe([{"When": e["created_at"], "Actor": e["actor_id"], "Action": e["action"],
                   "Outcome": e["outcome"], "Category": e["category"], "Event": e["event_id"]}
                  for e in open_events], width="stretch", hide_index=True)
    reviewer = str(user.get("username") or "").strip()
    with st.form("security_review_form", clear_on_submit=True):
        choice = st.selectbox("Event", options=[e["event_id"] for e in open_events],
                              format_func=lambda k: next(e["action"] + " · " + e["event_id"][:8]
                                                         for e in open_events if e["event_id"] == k))
        decision = st.selectbox("Decision", options=list(se.DECISIONS))
        reason = st.text_input("Reason (required)")
        if st.form_submit_button("Record review"):
            try:
                with session_factory() as db:
                    se.record_review(db.connection().connection.dbapi_connection, event_id=choice,
                                     reviewer=reviewer, decision=decision, reason=reason)
                    db.commit()
                st.success("Review recorded.")
            except ValueError as exc:
                st.error(str(exc))
            except Exception:  # noqa: BLE001
                st.error("Review could not be recorded.")


def _login_event_rows(conn) -> list[dict]:
    """Recent audit events in the shape the monitoring functions expect."""
    with conn.cursor() as cur:
        cur.execute("SELECT actor_id, action, outcome, resource_id, created_at FROM audit_events "
                    "ORDER BY created_at DESC LIMIT 5000")
        return [{"actor_id": a, "action": ac, "outcome": o, "resource_id": r, "created_at": c}
                for a, ac, o, r, c in cur.fetchall()]


def render_progress_charts(*, session_factory) -> None:
    """Read-only charts: cases by status, workflow tasks by timeliness, fields decided across cases."""
    from datetime import datetime, timezone

    import pandas as pd

    from src.analytics.progress_counts import cases_by_status, tasks_by_sla
    from src.ui.progress import percent_text, share

    st.subheader("Progress")
    try:
        with session_factory() as db:
            conn = db.connection().connection.dbapi_connection
            with conn.cursor() as cur:
                cur.execute("SELECT status FROM audit_cases")
                statuses = [r[0] for r in cur.fetchall()]
                cur.execute("SELECT status, due_at FROM workflow_tasks")
                tasks = cur.fetchall()
                cur.execute("SELECT COUNT(*), SUM(CASE WHEN COALESCE(decision,'')<>'' THEN 1 ELSE 0 END) "
                            "FROM field_reviews")
                field_total, field_decided = cur.fetchone()
            db.rollback()
    except Exception:  # noqa: BLE001
        st.error("Progress data could not be loaded.")
        return

    left, right = st.columns(2)
    by_status = cases_by_status(statuses)
    with left:
        st.caption("Cases by status")
        if by_status:
            st.bar_chart(pd.Series(by_status, name="Cases"), horizontal=True,
                         height=max(160, 42 * len(by_status) + 60))
        else:
            st.info("No cases yet.")
    by_sla = tasks_by_sla(tasks, datetime.now(timezone.utc))
    with right:
        st.caption("Workflow tasks by timeliness")
        if by_sla:
            st.bar_chart(pd.Series(by_sla, name="Tasks"), horizontal=True,
                         height=max(160, 42 * len(by_sla) + 60))
        else:
            st.info("No workflow tasks yet.")
    decided = share(int(field_decided or 0), int(field_total or 0))
    st.progress(decided if decided is not None else 0.0,
                text=f"Fields with a decision across all cases: {percent_text(decided)}")


def sidebar_bar_html(counts: dict[str, int]) -> str:
    """Horizontal bars as plain HTML, readable on the dark sidebar (no chart theme needed)."""
    from html import escape

    if not counts:
        return ""
    top = max(counts.values()) or 1
    rows = []
    for label, value in counts.items():
        width = max(4, round(100 * value / top))
        rows.append(
            f"<div style='margin:4px 0;color:#e6edf5;font-size:0.8rem'>{escape(label)} · <b>{value}</b>"
            f"<div style='background:#1f4e5f;height:8px;border-radius:4px;margin-top:2px'>"
            f"<div style='background:#2bb3a6;height:8px;width:{width}%;border-radius:4px'></div></div></div>")
    return "".join(rows)


def render_sidebar_totals(*, session_factory) -> None:
    """Left-hand panel: totals across the whole workspace, read-only. Empty when data cannot be read."""
    from datetime import datetime, timezone

    from src.analytics.progress_counts import cases_by_status, tasks_by_sla

    try:
        with session_factory() as db:
            conn = db.connection().connection.dbapi_connection
            with conn.cursor() as cur:
                cur.execute("SELECT status FROM audit_cases")
                statuses = [r[0] for r in cur.fetchall()]
                cur.execute("SELECT status, due_at FROM workflow_tasks")
                tasks = cur.fetchall()
                cur.execute("SELECT COUNT(*) FROM audit_findings "
                            "WHERE review_status = 'ACCEPTED' AND status IN ('OPEN', 'RETURNED')")
                awaiting_response = cur.fetchone()[0]
            db.rollback()
    except Exception:  # noqa: BLE001
        st.caption("Totals unavailable.")
        return

    overdue = tasks_by_sla(tasks, datetime.now(timezone.utc)).get("Overdue", 0)
    st.markdown(
        "<div style='color:#9fb3c8;font-size:0.75rem;letter-spacing:0.08em'>TOTALS</div>"
        f"<div style='color:#e6edf5;font-size:0.9rem;margin-top:4px'>Cases <b>{len(statuses)}</b></div>"
        f"<div style='color:#e6edf5;font-size:0.9rem'>Overdue tasks <b>{overdue}</b></div>"
        f"<div style='color:#e6edf5;font-size:0.9rem'>Findings awaiting response <b>{int(awaiting_response)}</b></div>",
        unsafe_allow_html=True,
    )
    by_status = cases_by_status(statuses)
    if by_status:
        st.markdown("<div style='color:#9fb3c8;font-size:0.75rem;margin-top:10px'>CASES BY STATUS</div>"
                    + sidebar_bar_html(by_status), unsafe_allow_html=True)
