from decimal import Decimal as D

import pytest

from src.audit_engine import findings as fd
from src.audit_engine import loan_calc as lc

BASE = dict(loan_reference="HL-2026-004218", description="EMI differs", severity="High", audit_rule="CALC-EMI-001",
            source_document="agreement.pdf", page=3, evidence="EMI INR 60,000", confidence=0.8,
            limitations="monthly reducing balance assumed", corrective_action="Request lender workings", maker="maker1")


def make(**kw):
    return fd.create_finding(**{**BASE, **kw})


def test_all_thirteen_fields_present_and_defaults_safe():
    f = make(financial_impact="7930.61")
    for name in ("finding_id", "loan_reference", "description", "severity", "financial_impact", "audit_rule",
                 "source_document", "page", "evidence", "confidence", "limitations", "review_status",
                 "corrective_action", "closure_status"):
        assert getattr(f, name) not in (None, "") or name == "financial_impact"
    assert f.financial_impact == D("7930.61") and f.review_status == "PENDING_HUMAN_REVIEW" and f.closure_status == "OPEN"
    assert f.history and f.history[0][2] == "created"


@pytest.mark.parametrize("field", ["loan_reference", "description", "audit_rule", "source_document", "evidence",
                                   "limitations", "corrective_action", "maker"])
def test_missing_mandatory_field_rejected(field):
    with pytest.raises(fd.FindingError):
        make(**{field: "  "})


@pytest.mark.parametrize("kw", [{"severity": "Urgent"}, {"page": 0}, {"page": True}, {"page": "3"},
                                {"confidence": 1.5}, {"confidence": -0.1}])
def test_invalid_values_rejected(kw):
    with pytest.raises(fd.FindingError):
        make(**kw)


def test_finding_id_is_deterministic():
    assert make().finding_id == make().finding_id != make(page=4).finding_id


def test_severity_mapping_boundaries():
    assert fd.severity_for_impact(D("300000"), 6000000) == "Critical"   # 5.0%
    assert fd.severity_for_impact(D("299999"), 6000000) == "High"
    assert fd.severity_for_impact(D("60000"), 6000000) == "High"        # 1.0%
    assert fd.severity_for_impact(D("6000"), 6000000) == "Medium"       # 0.1%
    assert fd.severity_for_impact(D("5999"), 6000000) == "Low"
    assert fd.severity_for_impact(None, 6000000) == "Medium"
    with pytest.raises(fd.FindingError):
        fd.severity_for_impact(D("1"), 0)


def test_from_verification_acceptable_gives_no_finding_and_discrepancy_does():
    common = dict(loan_reference="HL-1", principal=6000000, audit_rule="CALC-EMI-001", source_document="a.pdf", page=2, maker="m")
    ok = lc.verify_value("emi", "52069.39", "52069.39", "formula")
    assert fd.from_verification(ok, **common) is None
    assert fd.from_verification(lc.verify_value("emi", "52069", "52069.39", "formula"), **common) is None
    bad = lc.verify_value("emi", "60000", "52069.39", "formula", evidence={"quote": "EMI 60,000"})
    f = fd.from_verification(bad, **common)
    assert f.financial_impact == D("7930.61") and f.severity == "Medium" and f.review_status == "PENDING_HUMAN_REVIEW"
    assert "tolerances are proposed" in f.limitations


def test_unreadable_evidence_becomes_a_finding_not_a_pass():
    v = lc.verify_value("emi", "illegible", "52069.39", "formula")
    f = fd.from_verification(v, loan_reference="HL-1", principal=6000000, audit_rule="R", source_document="a.pdf", page=1, maker="m")
    assert f is not None and "not a pass" in f.limitations.lower() and f.financial_impact is None


def test_maker_checker_and_human_only():
    f = make()
    with pytest.raises(fd.FindingError):
        fd.review(f, actor="maker1", actor_type="HUMAN", decision="ACCEPTED", comment="ok")      # same person
    with pytest.raises(fd.FindingError):
        fd.review(f, actor="ai-agent", actor_type="AI", decision="ACCEPTED", comment="ok")        # software
    with pytest.raises(fd.FindingError):
        fd.review(f, actor="checker1", actor_type="HUMAN", decision="PENDING_HUMAN_REVIEW", comment="x")
    with pytest.raises(fd.FindingError):
        fd.review(f, actor="checker1", actor_type="HUMAN", decision="ACCEPTED", comment=" ")
    r = fd.review(f, actor="checker1", actor_type="HUMAN", decision="ACCEPTED", comment="confirmed with workings")
    assert r.review_status == "ACCEPTED" and r.reviewer == "checker1" and f.review_status == "PENDING_HUMAN_REVIEW"
    assert len(r.history) == 2 and r.history[0] == f.history[0]


def test_closure_rules():
    f = make()
    with pytest.raises(fd.FindingError):
        fd.close(f, actor="checker1", actor_type="HUMAN", comment="done")  # not accepted
    acc = fd.review(f, actor="checker1", actor_type="HUMAN", decision="ACCEPTED", comment="ok")
    with pytest.raises(fd.FindingError):
        fd.close(acc, actor="maker1", actor_type="HUMAN", comment="done")
    with pytest.raises(fd.FindingError):
        fd.close(acc, actor="bot", actor_type="SYSTEM", comment="done")
    closed = fd.close(acc, actor="checker2", actor_type="HUMAN", comment="corrective action evidenced")
    assert closed.closure_status == "CLOSED" and len(closed.history) == 3
    with pytest.raises(fd.FindingError):
        fd.review(closed, actor="checker3", actor_type="HUMAN", decision="REJECTED", comment="late")
