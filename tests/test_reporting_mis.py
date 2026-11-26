from datetime import datetime, timezone

from src.reporting.mis import build_finding_mis
from src.reporting.exports import export_csv, export_json


def sample_findings():
    return [
        {"finding_id": "F1", "loan_id": "L1", "branch_id": "B1",
         "rule_id": "PRE-001", "outcome": "FAIL", "severity": "HIGH",
         "status": "OPEN", "observation": "Evidence missing",
         "requires_human_signoff": True},
        {"finding_id": "F2", "loan_id": "L2", "branch_id": "B1",
         "rule_id": "POST-001", "outcome": "UNABLE_TO_CHECK", "severity": "MEDIUM",
         "status": "CLOSED", "observation": "Unreadable evidence",
         "requires_human_signoff": True},
        {"finding_id": "F3", "loan_id": "L3", "branch_id": "B2",
         "rule_id": "PRE-001", "outcome": "PASS", "severity": "LOW",
         "status": "RESPONDED", "observation": "Validated",
         "requires_human_signoff": False},
    ]


def test_mis_summary_counts_and_unknown_are_separate():
    report = build_finding_mis(sample_findings(), datetime(2026, 1, 1, tzinfo=timezone.utc))
    assert report["summary"] == {
        "total_findings": 3, "open_findings": 1, "closed_findings": 1,
        "failed_findings": 1, "unable_to_check": 1, "requiring_human_signoff": 2,
    }
    assert report["by_outcome"]["UNABLE_TO_CHECK"] == 1
    assert report["by_branch"][0]["branch_id"] == "B1"
    assert report["by_branch"][0]["total"] == 2


def test_empty_mis_is_valid():
    report = build_finding_mis([])
    assert report["summary"]["total_findings"] == 0
    assert report["findings"] == []


def test_csv_export_has_headers_and_rows():
    report = build_finding_mis(sample_findings())
    csv_data = export_csv(report).decode("utf-8-sig")
    assert "finding_id,loan_id,branch_id" in csv_data
    assert "F1,L1,B1" in csv_data


def test_json_export_is_valid_json():
    import json
    payload = json.loads(export_json(build_finding_mis(sample_findings())))
    assert payload["report_name"] == "HeronIDP Audit Finding MIS"
    assert len(payload["findings"]) == 3


def test_object_inputs_supported():
    class Finding:
        finding_id = "F9"
        loan_id = "L9"
        branch_id = "B9"
        rule_id = "POST-009"
        outcome = "FAIL"
        severity = "HIGH"
        status = "OPEN"
        observation = "Mismatch"
        created_at = None
        requires_human_signoff = True
    report = build_finding_mis([Finding()])
    assert report["summary"]["failed_findings"] == 1
