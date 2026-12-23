"""Form-to-facts conversion for the audit report panel (Step 5 UI). Synthetic values only."""
from datetime import date
from decimal import Decimal

import pytest

from src.regulatory.prepayment import FactsError
from src.ui.audit_report_panel import build_facts


def _form(**over):
    base = {"sanction_date": date(2026, 3, 1), "lender_subtype": "COMMERCIAL_BANK", "rate_type": "FLOATING",
            "borrower_individual": True, "business_purpose": False, "prepayment_date": date(2027, 6, 1),
            "prepayment_charge": "20,000", "disclosed": True, "waived_earlier": False, "lender_initiated": False,
            "lock_in_months": 0, "sanctioned_amount": "5000000", "charge_added_after_sanction": None}
    base.update(over)
    return base


def test_form_values_become_loan_facts_with_numbers_parsed():
    facts = build_facts(_form())
    assert facts.prepayment_charge == Decimal("20000")
    assert facts.sanctioned_amount == Decimal("5000000")
    assert facts.lender_subtype == "COMMERCIAL_BANK"


def test_blank_subtype_is_left_missing_so_the_rules_report_it_not_guessed():
    from src.regulatory.prepayment import evaluate
    facts = build_facts(_form(lender_subtype=""))
    assert facts.lender_subtype is None
    pp02 = next(r for r in evaluate(facts) if r.rule_id == "PP-02")
    assert pp02.status == "VERIFY" and pp02.reason_code == "INSUFFICIENT_EVIDENCE"


def test_unsupported_subtype_typed_in_is_refused():
    with pytest.raises(FactsError):
        build_facts(_form(lender_subtype="NBFC"))


def test_non_numeric_charge_is_refused():
    with pytest.raises(FactsError):
        build_facts(_form(prepayment_charge="twenty thousand"))


def test_blank_charge_is_left_unrecorded_not_zero():
    assert build_facts(_form(prepayment_charge="")).prepayment_charge is None


def test_prefill_suggests_sanction_date_and_loan_amount_with_sources():
    from datetime import date as _d
    from src.ui.audit_report_panel import prefill_from_documents
    text = "Sanction date: 15-03-2026\nLoan amount: Rs 5,000,000\n"
    values, sources = prefill_from_documents({"sanction.pdf": text})
    assert values["sanction_date"] == _d(2026, 3, 15)
    assert values["loan_amount"] == "5000000"
    assert sources["sanction_date"].startswith("sanction.pdf offsets")


def test_prefill_suggests_nothing_when_documents_have_no_such_values():
    from src.ui.audit_report_panel import prefill_from_documents
    values, sources = prefill_from_documents({"blank.pdf": "nothing here"})
    assert values == {} and sources == {}


def test_demo_roles_map_to_drafting_approver_roles():
    from src.ui.audit_report_panel import DRAFT_ROLE_MAP, _roles
    from src.drafting.drafts import APPROVER_ROLES
    assert set(DRAFT_ROLE_MAP.values()) <= set(APPROVER_ROLES)
    assert _roles({"roles": ["auditor"]}) == {"REVIEWER"}
    assert _roles({"roles": ["viewer"]}) == set()
    assert _roles({"roles": ["maker"]}) == set()


def test_prefill_suggests_subtype_and_rate_only_when_stated():
    from src.ui.audit_report_panel import prefill_from_documents
    text = "Issued by Synthetic Regional Rural Bank. Interest: floating rate linked to benchmark."
    values, sources = prefill_from_documents({"sanction.pdf": text})
    assert values["lender_subtype"] == "REGIONAL_RURAL_BANK"
    assert values["rate_type"] == "FLOATING"
    assert "sanction.pdf" in sources["rate_type"]


def test_prefill_leaves_subtype_blank_when_document_only_names_a_bank():
    from src.ui.audit_report_panel import prefill_from_documents
    values, _ = prefill_from_documents({"x.pdf": "Lender: Synthetic Bank Limited"})
    assert "lender_subtype" not in values
