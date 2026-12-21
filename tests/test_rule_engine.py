"""Automated unit tests verifying mandatory banking controls."""
from src.audit_engine.rule_engine import AuditRuleEngine, AuditOutcome
from src.portfolio.branch_hierarchy import HierarchyManager, BranchNode
from src.ingestion.document_ingestor import compute_sha256
from src.reporting.mis_reporter import generate_audit_mis_summary

def test_missing_evidence_returns_unable_to_check():
    engine = AuditRuleEngine()
    finding = engine.evaluate_rule("RULE_001", None)
    assert finding.outcome == AuditOutcome.UNABLE_TO_CHECK
    assert finding.requires_human_signoff is True

def test_low_confidence_returns_unable_to_check():
    engine = AuditRuleEngine(min_confidence=0.85)
    evidence = {"value": "50000", "confidence": 0.60, "compliant": True}
    finding = engine.evaluate_rule("RULE_001", evidence)
    assert finding.outcome == AuditOutcome.UNABLE_TO_CHECK

def test_branch_hierarchy_scoping():
    hm = HierarchyManager()
    hm.register_branch(BranchNode("BR001", "Mumbai Main", "REG_WEST_1", "ZONE_WEST", "Maharashtra"))
    hm.register_branch(BranchNode("BR002", "Delhi CP", "REG_NORTH_1", "ZONE_NORTH", "Delhi"))
    assert len(hm.get_branches_by_scope("HEAD_OFFICE")) == 2
    assert len(hm.get_branches_by_scope("ZONAL_OFFICE", "ZONE_WEST")) == 1
    assert len(hm.get_branches_by_scope("BRANCH", "BR002")) == 1

def test_sha256_hash_deterministic():
    assert compute_sha256(b"synthetic-doc") == compute_sha256(b"synthetic-doc")

def test_mis_summary():
    summary = generate_audit_mis_summary([{"outcome": "PASS"}, {"outcome": "UNABLE_TO_CHECK"}])
    assert summary["total_checks"] == 2
    assert summary["unable_to_check_count"] == 1
