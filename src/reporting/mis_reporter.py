"""Management Information System (MIS) & Audit Exception Reporting."""
from typing import List, Dict, Any
from collections import Counter

def generate_audit_mis_summary(audit_records: List[Dict[str, Any]]) -> Dict[str, Any]:
    outcomes = Counter(rec.get("outcome", "UNABLE_TO_CHECK") for rec in audit_records)
    total = len(audit_records)
    return {
        "total_checks": total,
        "pass_count": outcomes.get("PASS", 0),
        "fail_count": outcomes.get("FAIL", 0),
        "unable_to_check_count": outcomes.get("UNABLE_TO_CHECK", 0),
        "exception_rate_pct": round(((outcomes.get("FAIL", 0) + outcomes.get("UNABLE_TO_CHECK", 0)) / total * 100), 2) if total else 0.0
    }
