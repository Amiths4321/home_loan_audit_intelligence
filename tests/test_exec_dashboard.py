"""Tests for the executive overview view and loader helpers. Synthetic data; no database."""
from datetime import datetime, timedelta, timezone

from streamlit.testing.v1 import AppTest

from src.analytics.loader import _parse_dt


def test_parse_dt_accepts_iso_and_adds_utc():
    parsed = _parse_dt("2026-12-10T09:30:00")
    assert parsed == datetime(2026, 12, 10, 9, 30, tzinfo=timezone.utc)


def test_parse_dt_accepts_z_suffix_and_dates():
    assert _parse_dt("2026-12-10T09:30:00Z").tzinfo is not None
    assert _parse_dt("2026-12-10").day == 10


def test_parse_dt_returns_none_for_blank_or_garbage():
    assert _parse_dt(None) is None
    assert _parse_dt("") is None
    assert _parse_dt("not a date") is None


def _app_script():
    import streamlit as st
    from datetime import datetime, timedelta, timezone
    from src.ui.exec_dashboard import render_executive_overview

    now = datetime.now(timezone.utc)
    cases = [
        {"case_id": "C1", "status": "OPEN", "branch_code": "B01", "opened_at": now - timedelta(days=2),
         "due_at": now - timedelta(days=1)},
        {"case_id": "C2", "status": "COMPLETED", "branch_code": "B02", "opened_at": now - timedelta(days=9)},
    ]
    findings = [
        {"severity": "HIGH", "review_status": "PENDING_HUMAN_REVIEW", "status": "OPEN",
         "created_at": now - timedelta(days=3), "reviewed_at": None},
        {"severity": "LOW", "review_status": "ACCEPTED", "status": "CLOSED",
         "created_at": now - timedelta(days=4), "reviewed_at": now - timedelta(days=2)},
    ]
    render_executive_overview(lambda: cases, lambda: findings)


def test_executive_view_renders_figures_and_labels_unavailable():
    at = AppTest.from_function(_app_script)
    at.run(timeout=30)
    assert not at.exception, at.exception
    labels = [m.label for m in at.metric]
    values = {m.label: m.value for m in at.metric}
    assert "Loan files processed" in labels
    assert values["Loan files processed"] == "2"
    assert values["Pending loan files"] == "1"
    assert values["Critical and high findings"] == "1"
    assert values["Pending maker-checker items"] == "1"
    # Every card exposes a source caption.
    captions = " ".join(c.value for c in at.caption)
    assert "Source: audit_findings.review_status" in captions


def test_executive_view_reports_load_failure_without_traceback():
    def broken_app():
        from src.ui.exec_dashboard import render_executive_overview

        def boom():
            raise RuntimeError("simulated database outage")

        render_executive_overview(boom, lambda: [])

    at = AppTest.from_function(broken_app)
    at.run(timeout=30)
    assert not at.exception
    assert any("could not be loaded" in e.value for e in at.error)
