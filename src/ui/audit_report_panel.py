"""Audit report and drafts panel (Reports section). Demo: loan facts are entered by hand.

Flow: enter loan facts -> rules run (VERIFY unless the registry allows a violation) -> per-loan report
-> drafts built from results -> a named approver with a reviewer role approves the exact text ->
export is available only then. Viewers can read the report but cannot approve.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Optional

import streamlit as st

from src.drafting.drafts import APPROVER_ROLES, ApprovalLog, DraftError, build_draft, export
from src.regulatory.prepayment import SUPPORTED_SUBTYPES, UNVERIFIED_SUBTYPES, FactsError, LoanFacts, evaluate
from src.reporting.loan_audit_report import build_loan_report, render_markdown

RATE_TYPES = ("FLOATING", "FIXED", "DUAL")
YES_NO = {"Yes": True, "No": False, "Not recorded": None}


def _dec(text: str) -> Optional[Decimal]:
    text = (text or "").strip()
    if not text:
        return None
    try:
        return Decimal(text.replace(",", ""))
    except InvalidOperation:
        raise FactsError(f"not a number: {text!r}")


def build_facts(form: dict) -> LoanFacts:
    """Turns the form values into LoanFacts. Raises FactsError for invalid or unsupported values."""
    sanction = form.get("sanction_date")
    prepay = form.get("prepayment_date")
    return LoanFacts(
        sanction_date=sanction, renewal_date=None,
        lender_subtype=form.get("lender_subtype") or None,
        borrower_individual=form.get("borrower_individual"),
        business_purpose=form.get("business_purpose"),
        mse_borrower=form.get("mse_borrower"),
        mse_evidence_ref=(form.get("mse_evidence_ref") or None),
        rate_type=form.get("rate_type") or None,
        floating_at_prepayment=form.get("floating_at_prepayment"),
        sanctioned_amount=_dec(form.get("sanctioned_amount", "")),
        prepayment_charge=_dec(form.get("prepayment_charge", "")),
        charge_disclosed_in_sanction_or_agreement=form.get("disclosed"),
        charge_waived_earlier_by_lender=form.get("waived_earlier"),
        prepayment_at_lender_instance=form.get("lender_initiated"),
        prepayment_date=prepay, lock_in_months=form.get("lock_in_months"),
        charge_added_after_sanction=form.get("charge_added_after_sanction"),
    )


DRAFT_ROLE_MAP = {"auditor": "REVIEWER", "admin": "REGULATORY_APPROVER"}


def _roles(user: dict) -> set:
    """Drafting roles: demo auditors are reviewers; demo administrators are regulatory approvers."""
    return {DRAFT_ROLE_MAP[str(r).lower()] for r in user.get("roles", []) if str(r).lower() in DRAFT_ROLE_MAP}


def prefill_from_documents(texts: dict) -> tuple[dict, dict]:
    """Suggested form values taken from document text. Returns (values, sources). Only values found
    in the text are suggested; anything else stays blank for a person to enter."""
    from src.documents.classify_facts import find_rate_type, find_subtype
    from src.documents.kfs import parse_kfs_text
    from src.documents.terms import extract_terms, parse_date
    values, sources = {}, {}
    for doc, text in texts.items():
        sub = find_subtype(text or "")
        if sub and "lender_subtype" not in values:
            values["lender_subtype"] = sub.value
            sources["lender_subtype"] = f"{doc} offsets {sub.start}-{sub.end} ('{sub.phrase}')"
        rate = find_rate_type(text or "")
        if rate and "rate_type" not in values:
            values["rate_type"] = rate.value
            sources["rate_type"] = f"{doc} offsets {rate.start}-{rate.end} ('{rate.phrase}')"
        terms = extract_terms(text or "")
        if "sanction_date" in terms and "sanction_date" not in values:
            d = parse_date(terms["sanction_date"].value)
            if d:
                values["sanction_date"] = d
                sources["sanction_date"] = f"{doc} offsets {terms['sanction_date'].start}-{terms['sanction_date'].end}"
        figs = parse_kfs_text(text or "")
        if "loan_amount" in figs and "loan_amount" not in values:
            values["loan_amount"] = str(figs["loan_amount"].value)
            sources["loan_amount"] = f"{doc} offsets {figs['loan_amount'].start}-{figs['loan_amount'].end}"
    return values, sources


def render_audit_report_panel(user: dict, log_path=None, documents: Optional[dict] = None, extract_text=None) -> None:
    """Uses the database stores when the database is reachable; otherwise the file stores."""
    from src.db.governance_store import connect_or_none
    conn = connect_or_none()
    try:
        _render(user, log_path, documents, extract_text, conn)
    finally:
        if conn is not None:
            conn.close()


def _render(user, log_path, documents, extract_text, conn) -> None:
    st.subheader("Loan audit report and drafts")
    st.caption("Storage: " + ("database" if conn is not None else "files (database not reachable)"))
    st.caption("Demo only: enter synthetic loan facts. All rule results are VERIFY until the registry is approved.")
    if documents and extract_text and st.button("Suggest values from scanned documents", key="rep_prefill"):
        texts = {}
        for name, content in documents.items():
            try:
                texts[name] = extract_text(name, content)[0]
            except Exception:  # noqa: BLE001
                continue
        values, sources = prefill_from_documents(texts)
        if "sanction_date" in values:
            st.session_state["rep_sanction"] = values["sanction_date"]
        if "loan_amount" in values:
            st.session_state["rep_amount"] = values["loan_amount"]
        if "lender_subtype" in values:
            st.session_state["rep_subtype"] = values["lender_subtype"]
        if "rate_type" in values:
            st.session_state["rep_rate"] = values["rate_type"]
        st.session_state["rep_sources"] = sources
        if not sources:
            st.info("No sanction date or loan amount was found in the scanned documents.")
    if st.session_state.get("rep_sources"):
        st.caption("Suggested from: " + "; ".join(f"{k}: {v}" for k, v in st.session_state["rep_sources"].items())
                   + ". Check against the source before relying on it.")
    with st.form("audit_facts_form"):
        c1, c2 = st.columns(2)
        loan_ref = c1.text_input("Loan reference (synthetic)", value="LN-SYN-0001")
        sanction = c2.date_input("Sanction date", value=date(2026, 3, 1), key="rep_sanction")
        amount_text = c1.text_input("Sanctioned amount (Rs)", value="5000000", key="rep_amount")
        subtype = c1.selectbox("Lender subtype (required)", options=[""] + sorted(SUPPORTED_SUBTYPES) + sorted(UNVERIFIED_SUBTYPES), key="rep_subtype")
        rate_type = c2.selectbox("Rate type", options=[""] + list(RATE_TYPES), key="rep_rate")
        individual = c1.selectbox("Individual borrower", options=list(YES_NO), index=0)
        business = c2.selectbox("Business purpose", options=list(YES_NO), index=1)
        prepay_date = c1.date_input("Prepayment date", value=date(2027, 6, 1))
        charge = c2.text_input("Prepayment charge (Rs)", value="0")
        disclosed = c1.selectbox("Charge disclosed in sanction or agreement", options=list(YES_NO), index=0)
        lock_in = c2.number_input("Lock-in months", min_value=0, value=0, step=1)
        submitted = st.form_submit_button("Run rules and build report")
    if submitted:
        st.session_state["rep_last"] = {"loan_ref": loan_ref, "sanction": sanction, "rate_type": rate_type,
                                        "individual": individual, "business": business, "prepay_date": prepay_date,
                                        "charge": charge, "disclosed": disclosed, "lock_in": lock_in,
                                        "amount_text": amount_text, "subtype": subtype}
    last = st.session_state.get("rep_last")
    if not last:
        return
    loan_ref, sanction, rate_type = last["loan_ref"], last["sanction"], last["rate_type"]
    individual, business, prepay_date = last["individual"], last["business"], last["prepay_date"]
    charge, disclosed, lock_in = last["charge"], last["disclosed"], last["lock_in"]
    amount_text, subtype = last["amount_text"], last["subtype"]
    form = {
        "sanction_date": sanction, "lender_subtype": subtype, "rate_type": rate_type,
        "borrower_individual": YES_NO[individual], "business_purpose": YES_NO[business],
        "prepayment_date": prepay_date, "prepayment_charge": charge,
        "disclosed": YES_NO[disclosed], "waived_earlier": False, "lender_initiated": False,
        "lock_in_months": int(lock_in), "sanctioned_amount": amount_text, "charge_added_after_sanction": None,
    }
    try:
        facts = build_facts(form)
        results = evaluate(facts)
    except FactsError as exc:
        st.error(f"Input refused: {exc}")
        return
    report = build_loan_report(loan_reference=loan_ref, sanction_date=sanction, rate_type=rate_type or None,
                               results=results, run_id=str(st.session_state.setdefault("_audit_run_id", "run-demo")),
                               rule_set="RBI/2025-26/64 (rules VERIFY; DR-01/DR-02 DRAFT, not enforced)")
    st.markdown(render_markdown(report))
    st.caption(f"Human-review items: {len(report['human_review_items'])}")
    if st.button("Save this report", key="rep_save"):
        if conn is not None:
            from src.db.governance_store import save_report_db

            digest = save_report_db(conn, report)
        else:
            from src.reporting.report_store import save_report

            digest = save_report(report)
        st.success(f"Saved. Report reference {digest[:12]}.")

    st.markdown("#### Drafts (approval required before export)")
    kind = st.selectbox("Draft type", ["FINDING_SUMMARY", "REVIEWER_NOTE", "BORROWER_NOTICE"], key="draft_kind")
    try:
        draft = build_draft(kind, loan_ref, results)
    except DraftError as exc:
        st.error(f"Draft refused: {exc}")
        return
    st.text_area("Draft text", draft.text, height=200, disabled=True, key="draft_text_view")
    if conn is not None:
        from src.db.governance_store import DbApprovalLog
        log = DbApprovalLog(conn)
    else:
        log = ApprovalLog(log_path) if log_path else ApprovalLog()
    approved = log.is_approved(draft)
    st.write(f"Status: {'APPROVED' if approved else 'DRAFT'}")
    roles = _roles(user)
    can_approve = bool(roles & set(APPROVER_ROLES))
    if st.button("Approve this exact text", disabled=not can_approve or approved, key="approve_draft"):
        try:
            log.approve(draft, user.get("username", ""), list(roles), "Reviewed against the cited rules and sources")
            st.success("Approved. Export is now available.")
            st.rerun()
        except DraftError as exc:
            st.error(str(exc))
    if not can_approve:
        st.caption("Your role cannot approve drafts. Export needs an approved draft.")
    if approved:
        st.download_button("Export approved draft", export(draft, log), file_name=f"draft_{kind}.txt",
                           key="export_draft")
