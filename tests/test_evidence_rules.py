from src.audit_engine.evidence_rules import (
    PRE_DISBURSEMENT_RULES, POST_DISBURSEMENT_RULES,
    evaluate_evidence_rule, evaluate_loan_evidence,
)

def test_missing_required_evidence_is_unable_to_check():
    results = evaluate_loan_evidence("SANCTIONED", [])
    assert len(results) == 4
    assert all(item["outcome"] == "UNABLE_TO_CHECK" for item in results)

def test_ocr_extracted_but_not_reviewed_is_not_pass():
    result = evaluate_evidence_rule(
        PRE_DISBURSEMENT_RULES[0],
        {"document_id": "D1", "sha256": "a" * 64, "review_status": "PENDING", "compliant": True},
    )
    assert result["outcome"] == "UNABLE_TO_CHECK"
    assert result["human_validated"] is False

def test_human_validated_compliant_evidence_passes():
    result = evaluate_evidence_rule(
        PRE_DISBURSEMENT_RULES[0],
        {"document_id": "D1", "sha256": "a" * 64, "review_status": "VALIDATED", "compliant": True},
    )
    assert result["outcome"] == "PASS"
    assert result["requires_human_signoff"] is True
    assert result["evidence_document_id"] == "D1"

def test_human_rejected_evidence_fails():
    result = evaluate_evidence_rule(
        PRE_DISBURSEMENT_RULES[1],
        {"review_status": "REJECTED", "document_id": "D2"},
    )
    assert result["outcome"] == "FAIL"
    assert result["human_validated"] is True

def test_human_validated_without_decision_is_unable_to_check():
    result = evaluate_evidence_rule(PRE_DISBURSEMENT_RULES[2], {"review_status": "VALIDATED"})
    assert result["outcome"] == "UNABLE_TO_CHECK"

def test_disbursed_loan_uses_post_disbursement_requirements():
    results = evaluate_loan_evidence("DISBURSED", [])
    assert len(results) == 3
    assert {item["rule_id"] for item in results} == {r.rule_id for r in POST_DISBURSEMENT_RULES}

def test_unknown_loan_status_fails_closed():
    result = evaluate_loan_evidence("UNKNOWN", [])
    assert result[0]["outcome"] == "UNABLE_TO_CHECK"
    assert result[0]["rule_id"] == "EVD-STATUS-001"

def test_document_sha256_is_carried_to_finding():
    result = evaluate_evidence_rule(
        PRE_DISBURSEMENT_RULES[3],
        {"review_status": "VALIDATED", "compliant": False, "sha256": "b" * 64},
    )
    assert result["evidence_sha256"] == "b" * 64
    assert result["outcome"] == "FAIL"
