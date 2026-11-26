"""Enterprise Audit Rule Engine with UNABLE_TO_CHECK enforcement."""
from enum import Enum
from typing import Optional, Dict, Any

class AuditOutcome(str, Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    UNABLE_TO_CHECK = "UNABLE_TO_CHECK"  # Mandatory control for missing/unreadable evidence

def evaluate_rule(rule_id: str, evidence: Optional[Dict[str, Any]], min_confidence: float = 0.85) -> AuditOutcome:
    if not evidence or evidence.get("value") is None:
        return AuditOutcome.UNABLE_TO_CHECK
    if evidence.get("confidence", 0.0) < min_confidence:
        return AuditOutcome.UNABLE_TO_CHECK
    return AuditOutcome.PASS if evidence.get("compliant") else AuditOutcome.FAIL
