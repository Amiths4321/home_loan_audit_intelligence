"""Streamlit panel for reviewed findings (Findings & Exceptions tab).

Kept free of application globals so it can be tested on its own. Every rule (state machine,
creator/responder/closer separation, case locks, entitlement) is enforced by
src.findings.service and the database triggers; this module only collects input and shows
results.
"""
from __future__ import annotations

import logging

import pandas as pd
import streamlit as st
from sqlalchemy.orm import Session

from src.findings import service as fsvc
from src.findings.access import ui_actor
from src.findings.errors import FindingServiceError

logger = logging.getLogger(__name__)


def structured_schema_ready(engine) -> bool:
    """True when migration e8b5c2d91f47 (findings persistence) is present. Read-only inspection."""
    from sqlalchemy import inspect

    try:
        inspector = inspect(engine)
        return "finding_evidence" in inspector.get_table_names() and "audit_case_id" in {
            c["name"] for c in inspector.get_columns("audit_findings")
        }
    except Exception:
        logger.exception("Structured findings schema check failed")
        return False


def _title(value):
    return str(value or "").replace("_", " ").title()


def render_findings_panel(engine, *, case_id: str, user: str, can_make: bool, can_check: bool, entitled: bool) -> None:
    """Render reviewed findings for one case. `entitled` is the application's can_view_case result."""
    if not entitled:
        st.warning("You do not have access to this case's findings.")
        return
    actor = ui_actor(
        user, can_make=can_make, can_check=can_check,
        case_entitlement=lambda cid: cid == case_id and entitled,
    )

    def run(action):
        """Execute one service action in its own transaction and report errors safely."""
        with Session(engine) as session:
            try:
                result = action(session)
                fsvc.commit(session)
                return result
            except FindingServiceError as exc:
                session.rollback()
                st.error(str(exc))
            except Exception:
                session.rollback()
                logger.exception("Structured finding action failed")
                st.error("The action could not be completed.")
        return None

    with Session(engine) as session:
        try:
            views = fsvc.list_findings(session, actor, audit_case_id=case_id, limit=200)
            rows = [
                {
                    "Finding": v.finding.finding_id, "Rule": v.finding.rule_id,
                    "Severity": _title(v.finding.severity), "Review": _title(v.finding.review_status),
                    "Workflow": _title(v.finding.status),
                    "Financial impact": f"{v.finding.financial_impact:,.2f}" if v.finding.financial_impact is not None else "—",
                    "Integrity": "Verified" if v.integrity_verified else "MISMATCH",
                }
                for v in views
            ]
            loaded = [(v, fsvc.history(session, actor, v.finding.finding_id)) for v in views]
        except FindingServiceError as exc:
            st.error(str(exc))
            return
    if rows:
        st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
    else:
        st.caption("No reviewed findings have been recorded for this case.")

    for view, events in loaded:
        f = view.finding
        with st.expander(f"{f.finding_id} — {_title(f.severity)} — {_title(f.review_status)} / {_title(f.status)}"):
            if not view.integrity_verified:
                st.error("Integrity check failed: " + "; ".join(view.integrity_problems))
            st.write("**Finding:**", f.observation)
            st.write("**Rule:**", f.rule_id, " · **Confidence:**", f"{f.confidence}")
            st.write("**Source:**", f"{f.source_document_name}, page {f.source_page}")
            st.write("**Evidence:**", f.evidence)
            st.write("**Limitations:**", f.limitations)
            st.write("**Corrective action:**", f.corrective_action)
            st.caption(f"Created by {f.created_by_id} ({_title(f.created_by_type)}) · SHA-256 {f.content_sha256[:16]}…")
            if f.supersedes_finding_id:
                st.caption(f"Supersedes {f.supersedes_finding_id}")
            for ev in view.evidence:
                st.write(f"• {_title(ev.kind)}: {ev.excerpt or ev.extracted_value or ''}"
                         + (f" (calculation: {ev.calculation_method}, unrounded difference {ev.unrounded_difference})"
                            if ev.calculation_method else ""))
            if events:
                st.write("**History**")
                st.dataframe(
                    pd.DataFrame([{"When": e.created_at.isoformat(timespec="seconds"), "Who": e.actor_id,
                                   "Action": _title(e.action), "Outcome": _title(e.outcome)} for e in events]),
                    use_container_width=True, hide_index=True,
                )
            key = f"sf_{f.finding_id}"
            if f.closure_status == "CLOSED":
                st.success("Closed")
            if can_check and f.review_status in ("PENDING_HUMAN_REVIEW", "NEEDS_MORE_EVIDENCE"):
                comment = st.text_input("Review comment", key=f"{key}_c")
                for column, decision in zip(st.columns(3), ("ACCEPTED", "REJECTED", "NEEDS_MORE_EVIDENCE")):
                    if column.button(_title(decision), key=f"{key}_{decision}"):
                        if run(lambda s, d=decision: fsvc.triage(s, actor, f.finding_id, d, comment)):
                            st.rerun()
            if can_make and f.review_status == "ACCEPTED" and f.status in ("OPEN", "RETURNED"):
                text = st.text_area("Branch response", key=f"{key}_r")
                if st.button("Submit response", key=f"{key}_respond"):
                    if run(lambda s: fsvc.respond(s, actor, f.finding_id, text)):
                        st.rerun()
            if can_check and f.review_status == "ACCEPTED" and f.status in ("RESPONDED", "CLOSED"):
                remarks = st.text_input("Remarks", key=f"{key}_m")
                options = ("RETURN", "CLOSE") if f.status == "RESPONDED" else ("REOPEN",)
                for column, decision in zip(st.columns(len(options)), options):
                    if column.button(_title(decision), key=f"{key}_{decision}"):
                        if run(lambda s, d=decision: fsvc.checker_decision(s, actor, f.finding_id, d, remarks)):
                            st.rerun()

    if can_check:
        with st.expander("Record a new finding"):
            with st.form("sf_new_finding", clear_on_submit=False):
                rule = st.text_input("Rule / check")
                description = st.text_area("Finding")
                severity = st.selectbox("Severity", ["Critical", "High", "Medium", "Low", "Informational"], index=2)
                doc_name = st.text_input("Source document")
                page = st.number_input("Source page", min_value=1, value=1, step=1)
                evidence = st.text_area("Evidence (quote or reference)")
                confidence = st.number_input("Confidence (0-1)", min_value=0.0, max_value=1.0, value=0.8, step=0.05)
                limitations = st.text_area("Limitations")
                action = st.text_area("Corrective action")
                submitted = st.form_submit_button("Submit for human review")
            if submitted:
                new = fsvc.NewFinding(
                    audit_case_id=case_id, rule_id=rule, description=description, severity=severity,
                    source_document_name=doc_name, source_page=int(page), evidence=evidence,
                    confidence=f"{confidence:.3f}", limitations=limitations, corrective_action=action,
                )
                if run(lambda s: fsvc.create_finding(s, actor, new)):
                    st.success("Finding recorded and sent for independent review.")
                    st.rerun()



