"""Regulatory rule registry: loading, validation and the approval gate (synthetic fixtures)."""
import json
from datetime import date
from pathlib import Path

import pytest

from src.regulatory.registry import RegistryError, load_registry

REG_PATH = Path(__file__).resolve().parents[1] / "config" / "regulatory_rules.json"
ALLOW_PATH = Path(__file__).resolve().parents[1] / "config" / "active_rule_allowlist.json"
TODAY = date(2026, 12, 23)   # fixed reference date for validation in tests


def _write(tmp_path, rules):
    data = json.loads(REG_PATH.read_text(encoding="utf-8"))
    data["rules"] = rules
    path = tmp_path / "r.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def _base_rule(**over):
    rule = json.loads(REG_PATH.read_text(encoding="utf-8"))["rules"][0]   # PP-01
    rule.update(over)
    return rule


def _load(tmp_path, rules):
    return load_registry(_write(tmp_path, rules), today=TODAY)


def test_shipped_registry_loads_and_every_rule_is_verify():
    reg = load_registry(REG_PATH, today=TODAY)
    draft_ids = {r.rule_id for r in reg.all() if r.status == "DRAFT"}
    assert draft_ids == {"DR-01", "DR-02"}
    other = {r.rule_id: r.status for r in reg.all() if r.rule_id not in {"DR-01", "DR-02"}}
    assert set(other.values()) == {"VERIFY"}
    allow = json.loads(ALLOW_PATH.read_text(encoding="utf-8"))["allowed_active"]
    active = {r.rule_id for r in reg.all() if r.status == "ACTIVE"}
    assert active == set(allow)
    assert all(r.approved_by is None for r in reg.all())
    assert all(r.last_verification_date is None for r in reg.all())


def test_rule_cannot_confirm_violation_while_verify():
    assert load_registry(REG_PATH, today=TODAY).get("PP-05").may_confirm_violation(date(2027, 1, 1)) is False


def test_unknown_status_is_refused(tmp_path):
    with pytest.raises(RegistryError):
        _load(tmp_path, [_base_rule(status="MAYBE")])


def test_supersession_must_follow_effective_date(tmp_path):
    with pytest.raises(RegistryError):
        _load(tmp_path, [_base_rule(supersession_date="2025-01-01")])


def test_duplicate_rule_id_is_refused(tmp_path):
    rule = _base_rule()
    with pytest.raises(RegistryError):
        _load(tmp_path, [rule, dict(rule)])


def test_missing_field_is_refused(tmp_path):
    rule = _base_rule()
    del rule["clause"]
    with pytest.raises(RegistryError):
        _load(tmp_path, [rule])


def test_active_rule_without_approver_is_refused(tmp_path):
    rule = _base_rule(status="ACTIVE", approved_by=None, last_verification_date="2026-06-01")
    with pytest.raises(RegistryError):
        _load(tmp_path, [rule])


def test_active_rule_without_verification_date_is_refused(tmp_path):
    rule = _base_rule(status="ACTIVE", approved_by="reviewer1", last_verification_date=None)
    with pytest.raises(RegistryError):
        _load(tmp_path, [rule])


def test_active_rule_without_verified_effective_date_is_refused(tmp_path):
    rule = _base_rule(status="ACTIVE", approved_by="reviewer1", last_verification_date="2026-06-01",
                      effective_date=None)
    with pytest.raises(RegistryError):
        _load(tmp_path, [rule])


def test_verification_date_before_publication_is_refused_as_fabricated(tmp_path):
    rule = _base_rule(last_verification_date="2025-01-01")   # publication is 2025-07-02
    with pytest.raises(RegistryError):
        _load(tmp_path, [rule])


def test_verification_date_in_the_future_is_refused_as_fabricated(tmp_path):
    rule = _base_rule(last_verification_date="2027-01-01")
    with pytest.raises(RegistryError):
        _load(tmp_path, [rule])


def test_unparseable_verification_date_is_refused(tmp_path):
    rule = _base_rule(last_verification_date="22/12/2026")
    with pytest.raises(RegistryError):
        _load(tmp_path, [rule])


def test_active_approved_verified_rule_may_confirm_violation_only_in_effect(tmp_path):
    rule = _base_rule(status="ACTIVE", approved_by="reviewer1", last_verification_date="2026-06-01")
    r = _load(tmp_path, [rule]).get("PP-01")
    assert r.may_confirm_violation(date(2026, 1, 1)) is True
    assert r.may_confirm_violation(date(2025, 12, 31)) is False


def test_regulatory_rule_is_not_activated_by_a_policy_consistency_kind(tmp_path):
    rule = _base_rule(kind="POLICY_CONSISTENCY", status="ACTIVE", approved_by="reviewer1",
                      last_verification_date="2026-06-01")
    assert _load(tmp_path, [rule]).get("PP-01").may_confirm_violation(date(2026, 6, 1)) is False


def test_unknown_kind_is_refused(tmp_path):
    with pytest.raises(RegistryError):
        _load(tmp_path, [_base_rule(kind="OPINION")])


def test_superseded_date_ends_the_rule(tmp_path):
    rule = _base_rule(status="ACTIVE", approved_by="reviewer1", last_verification_date="2026-06-01",
                      supersession_date="2027-01-01")
    r = _load(tmp_path, [rule]).get("PP-01")
    assert r.in_effect(date(2026, 12, 31)) is True
    assert r.in_effect(date(2027, 1, 1)) is False


def test_rule_without_verified_effective_date_is_never_in_effect(tmp_path):
    rule = _base_rule(effective_date=None)
    assert _load(tmp_path, [rule]).get("PP-01").in_effect(date(2027, 1, 1)) is False


def test_unknown_rule_id_raises():
    with pytest.raises(RegistryError):
        load_registry(REG_PATH, today=TODAY).get("NOPE-99")


def test_draft_rules_disabled_by_default():
    from src.regulatory.rate_and_credit import draft_switches

    switches = draft_switches()
    assert switches and all(v is False for v in switches.values())
