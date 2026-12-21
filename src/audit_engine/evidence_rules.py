"""Evidence-linked home-loan audit checks.

This module is additive: it does not replace the existing PRE-001..PRE-009 and
POST-001..POST-004 rule engine. Evidence is only treated as verified after an
explicit human review marker. Presence or OCR confidence alone never proves
compliance.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Optional

RULE_VERSION = "1.0.0"


@dataclass(frozen=True)
class EvidenceRule:
    rule_id: str
    phase: str
    document_type: str
    description: str
    severity: str = "HIGH"


# Requirements are starter control mappings, not RBI-mandated universal lists.
PRE_DISBURSEMENT_RULES = (
    EvidenceRule(
        "EVD-PRE-001",
        "PRE_DISBURSEMENT",
        "KYC_DOCUMENT",
        "KYC evidence must be present and human-validated.",
    ),
    EvidenceRule(
        "EVD-PRE-002",
        "PRE_DISBURSEMENT",
        "LEGAL_REPORT",
        "Legal scrutiny evidence must be present and human-validated.",
    ),
    EvidenceRule(
        "EVD-PRE-003",
        "PRE_DISBURSEMENT",
        "VALUATION_REPORT",
        "Property valuation evidence must be present and human-validated.",
    ),
    EvidenceRule(
        "EVD-PRE-004",
        "PRE_DISBURSEMENT",
        "SANCTION_LETTER",
        "Sanction evidence must be present and human-validated.",
        "CRITICAL",
    ),
)

POST_DISBURSEMENT_RULES = (
    EvidenceRule(
        "EVD-POST-001",
        "POST_DISBURSEMENT",
        "REPAYMENT_STATEMENT",
        "Repayment evidence must be present and human-validated.",
    ),
    EvidenceRule(
        "EVD-POST-002",
        "POST_DISBURSEMENT",
        "INSURANCE_DOCUMENT",
        "Insurance evidence must be present and human-validated.",
    ),
    EvidenceRule(
        "EVD-POST-003",
        "POST_DISBURSEMENT",
        "PROPERTY_DOCUMENT",
        "Property documentation evidence must be present and human-validated.",
    ),
)


def _normalise_docs(documents: Any) -> dict[str, list[Mapping[str, Any]]]:
    grouped: dict[str, list[Mapping[str, Any]]] = {}
    if isinstance(documents, Mapping):
        for doc_type, items in documents.items():
            values = items if isinstance(items, list) else [items]
            for item in values:
                if isinstance(item, Mapping):
                    grouped.setdefault(str(doc_type).upper(), []).append(item)
    elif isinstance(documents, list):
        for item in documents:
            if isinstance(item, Mapping):
                kind = str(item.get("document_type") or "UNKNOWN").upper()
                grouped.setdefault(kind, []).append(item)
    return grouped


def evaluate_evidence_rule(
    rule: EvidenceRule, evidence: Optional[Mapping[str, Any]]
) -> dict[str, Any]:
    """Evaluate one evidence record without interpreting OCR output as approval."""
    base = {
        "rule_id": rule.rule_id,
        "rule_version": RULE_VERSION,
        "phase": rule.phase,
        "document_type": rule.document_type,
        "severity": rule.severity,
        "requires_human_signoff": True,
        "human_validated": False,
        "evidence_document_id": None,
        "evidence_sha256": None,
    }
    if not evidence:
        return {
            **base,
            "outcome": "UNABLE_TO_CHECK",
            "observation": f"Required {rule.document_type} evidence is missing.",
        }

    base["evidence_document_id"] = evidence.get("document_id")
    base["evidence_sha256"] = evidence.get("sha256") or evidence.get("doc_hash")

    raw_scan = evidence.get("scan_status") or evidence.get("ingestion_status")
    if raw_scan is not None and str(raw_scan).upper() not in {"", "CLEAN"}:
        return {
            **base,
            "outcome": "UNABLE_TO_CHECK",
            "observation": (
                "Evidence has not passed malware scanning "
                "and controlled release."
            ),
        }

    review_status = str(evidence.get("review_status") or "").upper()
    if review_status not in {"VALIDATED", "REJECTED"}:
        return {
            **base,
            "outcome": "UNABLE_TO_CHECK",
            "observation": "Evidence is present but has not completed human validation.",
        }

    base["human_validated"] = True
    if review_status == "REJECTED":
        return {
            **base,
            "outcome": "FAIL",
            "observation": "Human reviewer rejected the submitted evidence.",
        }

    # A human reviewer must explicitly record the compliance decision.
    if evidence.get("compliant") is True:
        return {
            **base,
            "outcome": "PASS",
            "observation": "Human reviewer marked the evidence compliant.",
        }
    if evidence.get("compliant") is False:
        return {
            **base,
            "outcome": "FAIL",
            "observation": "Human reviewer marked the evidence non-compliant.",
        }
    return {
        **base,
        "outcome": "UNABLE_TO_CHECK",
        "observation": "Human validation is recorded but no compliance decision was supplied.",
    }


def evaluate_loan_evidence(
    loan_status: str,
    documents: Any,
) -> list[dict[str, Any]]:
    """Return phase-appropriate evidence checks for one loan.

    loan_status is expected to be the existing source status (e.g. SANCTIONED,
    DISBURSED). Unknown states fail closed and are not assumed to be either phase.
    """
    status = str(loan_status or "").upper()
    if status in {"SANCTIONED", "APPROVED", "PENDING_DISBURSEMENT"}:
        rules = PRE_DISBURSEMENT_RULES
    elif status == "DISBURSED":
        rules = POST_DISBURSEMENT_RULES
    else:
        return [
            {
                "rule_id": "EVD-STATUS-001",
                "rule_version": RULE_VERSION,
                "phase": "UNKNOWN",
                "document_type": None,
                "severity": "HIGH",
                "outcome": "UNABLE_TO_CHECK",
                "requires_human_signoff": True,
                "human_validated": False,
                "evidence_document_id": None,
                "evidence_sha256": None,
                "observation": f"Cannot select evidence rules for loan status '{status or 'MISSING'}'.",
            }
        ]

    grouped = _normalise_docs(documents)
    results = []
    for rule in rules:
        candidates = grouped.get(rule.document_type, [])
        # Prefer a human-validated candidate; otherwise use first candidate so
        # the outcome clearly remains UNABLE_TO_CHECK or records rejection.
        chosen = next(
            (
                d
                for d in candidates
                if str(d.get("review_status", "")).upper() in {"VALIDATED", "REJECTED"}
            ),
            candidates[0] if candidates else None,
        )
        results.append(evaluate_evidence_rule(rule, chosen))
    return results


def combine_legacy_and_evidence_findings(
    legacy_findings: Any, evidence_findings: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Combine outputs without mutating the legacy engine's records."""
    if hasattr(legacy_findings, "to_dict"):
        legacy = legacy_findings.to_dict(orient="records")
    else:
        legacy = list(legacy_findings or [])
    return [dict(item) for item in legacy] + [dict(item) for item in evidence_findings]
