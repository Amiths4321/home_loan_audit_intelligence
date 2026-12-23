"""Regulatory rule decisions (Administration). Recording a decision does NOT change any rule:
the registry still reads its configuration file. Only the regulatory approver role may record one."""
from __future__ import annotations

from datetime import date

import streamlit as st

from src.governance.governance import GovernanceError
from src.regulatory.registry import load_registry

APPROVER_FROM_DEMO = {"admin": "REGULATORY_APPROVER"}


def _roles(user: dict) -> set:
    return {APPROVER_FROM_DEMO[str(r).lower()] for r in user.get("roles", []) if str(r).lower() in APPROVER_FROM_DEMO}


def render_rule_decision_panel(user: dict, conn) -> None:
    st.markdown("#### Regulatory rule decisions")
    st.caption("A recorded decision does not activate a rule. Rules stay VERIFY until their primary source is checked and "
               "the registry is changed through its own approval.")
    reg = load_registry()
    roles = _roles(user)
    if not roles:
        st.info("Only the regulatory approver role can record a decision. Your role can view the history.")
    if conn is None:
        st.warning("Database not reachable: decisions cannot be recorded.")
        return
    if roles:
        with st.form("rule_decision_form"):
            rule_id = st.selectbox("Rule", reg.ids(), key="dec_rule")
            rule = reg.get(rule_id)
            st.write(f"Registry status now: {rule.status} (version {rule.version})")
            decision = st.selectbox("Decision", ["KEEP_VERIFY", "ACTIVATE", "DEACTIVATE", "SUPERSEDE", "REJECT"], key="dec_kind")
            checked = st.date_input("Date primary source was checked", value=None, key="dec_checked")
            effective = st.date_input("Verified effective date", value=None, key="dec_effective")
            rationale = st.text_area("Rationale (at least 20 characters)", key="dec_rationale")
            submitted = st.form_submit_button("Record decision")
        if submitted and checked is None:
            st.error("Enter the date the primary source was checked. A decision cannot be recorded without it.")
        elif submitted:
            from src.db.governance_store import record_rule_approval
            try:
                aid = record_rule_approval(
                    conn, rule_id=rule.rule_id, rule_version=rule.version, source_document_ref=rule.document_ref,
                    source_url=rule.official_source_url, source_checked_on=checked, approver=user.get("username", ""),
                    roles=list(roles), decision=decision, previous_status=rule.status,
                    new_status=("ACTIVE" if decision == "ACTIVATE" else rule.status),
                    effective_date=effective, rationale=rationale)
                st.success(f"Decision recorded ({aid[:8]}). The rule itself is unchanged.")
            except GovernanceError as exc:
                st.error(str(exc))
    with conn.cursor() as cur:
        cur.execute("SELECT rule_id, decision, previous_status, new_status, approver_user_id, approved_at "
                    "FROM regulatory_rule_approvals ORDER BY approved_at DESC LIMIT 20")
        rows = cur.fetchall()
    conn.rollback()
    st.markdown("**Recorded decisions**")
    if rows:
        st.dataframe([{"Rule": r[0], "Decision": r[1], "Before": r[2], "After": r[3], "Approver": r[4],
                       "At": str(r[5])} for r in rows], width="stretch", hide_index=True)
    else:
        st.info("No decisions recorded yet.")
