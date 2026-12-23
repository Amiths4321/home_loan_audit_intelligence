"""Tests for security-monitoring summaries. Synthetic audit events only."""
from src.security import monitoring as m


EVENTS = [
    {"actor_id": "u1", "action": "LOGIN", "outcome": "success"},
    {"actor_id": "u2", "action": "LOGIN", "outcome": "failure"},
    {"actor_id": "u2", "action": "login attempt", "outcome": "FAILED"},
    {"actor_id": "u2", "action": "login attempt", "outcome": "denied"},
    {"actor_id": "u3", "action": "AUTHORIZATION_DENIED", "outcome": "denied"},
    {"actor_id": "u4", "action": "role changed", "outcome": "success"},
    {"actor_id": "u5", "action": "report export", "outcome": "success"},
    {"actor_id": "u5", "action": "document upload", "outcome": "success"},
]


def test_login_and_failed_login_classification():
    assert len(m.login_events(EVENTS)) == 4
    assert len(m.failed_logins(EVENTS)) == 3
    assert m.failed_logins_by_actor(EVENTS) == {"u2": 3}


def test_denied_access_matches_outcome_or_marker():
    assert len(m.denied_access(EVENTS)) == 2


def test_privileged_activity_uses_administrative_category():
    assert len(m.privileged_activity(EVENTS)) == 2  # role changed, AUTHORIZATION_DENIED


def test_export_activity_detects_export_and_download():
    assert len(m.export_activity(EVENTS)) == 1


def test_failed_login_alert_not_evaluated_without_threshold():
    alert = m.failed_login_alert(EVENTS, None)
    assert alert.configured is False
    assert alert.triggered is False
    assert "not configured" in alert.detail


def test_failed_login_alert_triggers_at_configured_threshold():
    assert m.failed_login_alert(EVENTS, 3).triggered is True
    assert m.failed_login_alert(EVENTS, 4).triggered is False


def test_summary_reports_limitations_and_counts():
    s = m.summary(EVENTS, failed_login_threshold=None)
    assert s["total_events"] == len(EVENTS)
    assert s["failed_logins"] == 3
    assert any("Document view" in x for x in s["limitations"])
    assert s["alerts"][0].configured is False


def test_empty_input_is_safe():
    s = m.summary([])
    assert s["total_events"] == 0
    assert s["failed_logins_by_actor"] == {}
