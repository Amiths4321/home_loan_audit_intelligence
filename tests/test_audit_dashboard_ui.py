"""The Audit Trail tab renders real events, scopes non-privileged users, exposes no write controls."""
import json
import logging
from datetime import datetime, timezone

import psycopg
import pytest

logging.disable(logging.CRITICAL)
import app_v3_themed as app  # noqa: E402
import heron_pg  # noqa: E402
import src.db.models  # noqa: F401, E402
from src.db.base import Base  # noqa: E402
from streamlit.testing.v1 import AppTest  # noqa: E402


@pytest.fixture
def db(pg_url, pg_engine, monkeypatch):
    Base.metadata.create_all(pg_engine)
    c = heron_pg.connect(pg_url.replace("+psycopg", ""))
    heron_pg.apply_schema(c)
    for i, (actor, case, action) in enumerate([("alice", "CASE-A", "Case created"), ("bob", "CASE-B", "Case created"),
                                               ("carol", "CASE-A", "Audit approved / signed off")]):
        c.execute("INSERT INTO audit_events (event_id, actor_id, action, resource_type, resource_id, outcome, created_at, details) "
                  "VALUES (%s,%s,%s,'loan_case',%s,'success',%s,%s::json)",
                  (f"e{i}", actor, action, case, datetime(2026, 12, 1 + i, tzinfo=timezone.utc), json.dumps({"description": f"d{i}"})))
    c.commit()
    c.close()
    monkeypatch.setattr(app, "_workflow_db", lambda: heron_pg.connect(pg_url.replace("+psycopg", "")))
    return pg_url


def script(roles, case):
    import app_v3_themed as a
    import streamlit as st

    st.session_state["_heron_authenticated_user"] = {"username": "tester", "roles": ROLES}
    a._workflow_case_id = lambda: CASE
    a.DEV_MODE = False
    a.render_audit_dashboard()


def run(db, roles, case):
    src = f"ROLES={roles!r}\nCASE={case!r}\n"
    at = AppTest.from_function(script, args=(roles, case), default_timeout=60)
    at.session_state["_heron_authenticated_user"] = {"username": "tester", "roles": roles}
    import inspect, textwrap
    body = textwrap.dedent(inspect.getsource(script))
    at = AppTest.from_string(src + body + "\nscript(None, None)\n", default_timeout=60)
    return at.run()


def test_checker_sees_all_events_and_csv_download(db):
    at = run(db, ["checker"], "CASE-A")
    assert not at.exception
    assert len(at.dataframe) == 1 and len(at.dataframe[0].value) == 2  # default filter = current case (alice, carol)
    at.text_input(key="heron_ad_case").set_value("").run()
    assert not at.exception and len(at.dataframe[0].value) == 3
    assert [m.value for m in at.metric][0] == "3"
    assert all(t.endswith(tuple("0123456789")) and "+" not in t for t in at.dataframe[0].value["Time (UTC)"])


def test_non_privileged_user_is_limited_to_current_case_and_has_no_user_filter(db):
    at = run(db, ["auditor"], "CASE-A")
    assert not at.exception
    assert len(at.dataframe[0].value) == 2
    assert set(at.dataframe[0].value["User"]) == {"alice", "carol"}
    assert not [t for t in at.text_input if t.key in {"heron_ad_user", "heron_ad_case"}]


def test_category_filter_applies(db):
    at = run(db, ["checker"], "CASE-A")
    at.text_input(key="heron_ad_case").set_value("").run()
    at.multiselect(key="heron_ad_cats").set_value(["Approval / rejection"]).run()
    assert set(at.dataframe[0].value["User"]) == {"carol"}


def test_no_write_controls(db):
    at = run(db, ["checker"], "CASE-A")
    labels = " ".join(b.label.lower() for b in at.button)
    assert "delete" not in labels and "edit" not in labels


def _quality_script():
    import io
    import pandas as pd
    import streamlit as st
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate
    import app_v3_themed as a

    buf = io.BytesIO()
    SimpleDocTemplate(buf).build([Paragraph("The facility is repayable in equated monthly instalments as scheduled. " * 3, getSampleStyleSheet()["Normal"])])
    good = buf.getvalue()
    st.session_state["scan_pdfs"] = {"a.pdf": good, "copy.pdf": good, "bad.pdf": b"%PDF-1.7\n" + b"\x00junk" * 40}
    st.session_state["extraction_report"] = pd.DataFrame([
        {"Field": "Loan amount", "Value": "INR 6,000,000", "Page": 1},
        {"Field": "Interest rate / ROI", "Value": "8.50%", "Page": 1},
        {"Field": "Loan tenure", "Value": "240 months", "Page": 1},
        {"Field": "EMI", "Value": "INR 60,000", "Page": 2, "Document": "agreement.pdf"},
    ])
    a.render_document_quality()
    a.render_calculation_check()


def test_document_quality_and_calculation_check_render():
    at = AppTest.from_function(_quality_script, default_timeout=60).run()
    assert not at.exception
    quality = at.dataframe[0].value.set_index("Document")
    assert quality.loc["a.pdf", "Verdict"] == "READABLE" and quality.loc["bad.pdf", "Status"] == "CORRUPT"
    assert quality.loc["bad.pdf", "Usable as evidence"].startswith("No")
    assert any("Identical files" in w.value for w in at.warning)
    calc = at.dataframe[1].value.iloc[0]
    assert calc["Result"] == "DISCREPANCY" and calc["Calculated"] == "52069.39" and "agreement.pdf" in calc["Source"]
