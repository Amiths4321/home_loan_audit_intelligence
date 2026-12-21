"""Deterministic SHA-256 integrity hashes for the immutable part of a finding.

Hashed: the evidentiary content fixed at creation (case, loan link, rule, description,
source document and page, evidence text, confidence, limitations, corrective action,
rounded financial impact, creator, supersession link).
NOT hashed: anything mutable (review and workflow columns, lifecycle_version, timestamps)
and the hash itself. Representation: JSON with sorted keys, no whitespace, ASCII-escaped
text, fixed decimal formats. A version prefix separates this scheme from any future one.
"""
from __future__ import annotations

import hashlib
import json
from decimal import Decimal
from typing import Any, Mapping

HASH_VERSION = "heronidp.finding.v1"
EVIDENCE_HASH_VERSION = "heronidp.finding-evidence.v1"

FINDING_HASH_FIELDS = (
    "finding_id", "audit_case_id", "loan_id", "branch_id", "loan_record_id", "loan_reference",
    "rule_id", "outcome", "severity", "observation", "requires_human_signoff",
    "source_document_id", "source_document_name", "source_page", "evidence", "confidence",
    "limitations", "corrective_action", "financial_impact", "created_by_id", "created_by_type",
    "supersedes_finding_id", "supersede_reason",
)
EVIDENCE_HASH_FIELDS = (
    "evidence_id", "finding_id", "kind", "document_id", "document_sha256", "page", "field_name",
    "extracted_value", "excerpt", "extraction_method", "extraction_confidence",
    "calculation_method", "unrounded_extracted", "unrounded_calculated", "unrounded_difference",
    "rounding_mode", "rounding_scale", "tolerance", "created_by",
)
_FIXED_SCALE = {"financial_impact": 2, "confidence": 3, "extraction_confidence": 3}


def _canonical_value(name: str, value: Any):
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (Decimal, float, int)) and not isinstance(value, bool):
        d = value if isinstance(value, Decimal) else Decimal(str(value))
        if name in _FIXED_SCALE:
            return format(d.quantize(Decimal(1).scaleb(-_FIXED_SCALE[name])), "f")
        if name in ("source_page", "page", "rounding_scale"):
            return int(d)
        return format(d.normalize(), "f") if d != 0 else "0"
    return str(value)


def canonical_bytes(version: str, fields: tuple[str, ...], row: Mapping[str, Any]) -> bytes:
    body = {name: _canonical_value(name, row.get(name)) for name in fields}
    text = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return (version + "\n" + text).encode("ascii")


def content_hash(row: Mapping[str, Any]) -> str:
    return hashlib.sha256(canonical_bytes(HASH_VERSION, FINDING_HASH_FIELDS, row)).hexdigest()


def evidence_hash(row: Mapping[str, Any]) -> str:
    return hashlib.sha256(canonical_bytes(EVIDENCE_HASH_VERSION, EVIDENCE_HASH_FIELDS, row)).hexdigest()


def row_mapping(obj, fields: tuple[str, ...]) -> dict[str, Any]:
    return {name: getattr(obj, name) for name in fields}


def finding_is_intact(finding) -> bool:
    return content_hash(row_mapping(finding, FINDING_HASH_FIELDS)) == finding.content_sha256


def evidence_is_intact(item) -> bool:
    return evidence_hash(row_mapping(item, EVIDENCE_HASH_FIELDS)) == item.row_sha256
