"""Hash-chained audit trail: appends link, and any edit is detected."""
from src.security.audit_chain import AuditTrail


def test_chain_links_and_verifies():
    t = AuditTrail()
    t.append("login", actor_id="u1")
    t.append("upload", actor_id="u1")
    assert t.verify() == (True, None)


def test_tampering_is_detected():
    t = AuditTrail()
    t.append("a", actor_id="u1")
    t.append("b", actor_id="u1")
    t.append("c", actor_id="u1")
    t.entries()  # copies only
    t._entries[1]["outcome"] = "TAMPERED"
    ok, bad = t.verify()
    assert ok is False and bad == 2


def test_secrets_are_redacted_before_storage():
    t = AuditTrail()
    e = t.append("x", details={"password": "pw", "note": "ok"})
    assert e["details"]["password"] == "[REDACTED]" and e["details"]["note"] == "ok"


def test_trail_persists_and_reloads(tmp_path):
    path = tmp_path / "audit.jsonl"
    AuditTrail(path).append("a")
    AuditTrail(path).append("b")
    reloaded = AuditTrail(path)
    assert len(reloaded.entries()) == 2 and reloaded.verify() == (True, None)
