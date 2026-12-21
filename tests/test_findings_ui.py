"""Reviewed-findings panel rendered with Streamlit AppTest against a migrated scratch PostgreSQL database."""
import pytest
from sqlalchemy.orm import Session
from streamlit.testing.v1 import AppTest

from src.findings import service as svc
from src.findings.access import system_actor
from src.security.rbac import UserRole
from tests.findings_support import World, make_engine, new_finding


@pytest.fixture(scope="module")
def engine(migrated_pg_url):
    e = make_engine(migrated_pg_url)
    yield e
    e.dispose()


@pytest.fixture(scope="module")
def world(engine):
    return World(engine)


def page():
    import streamlit as st
    from sqlalchemy import create_engine
    from src.findings.ui_panel import render_findings_panel

    cfg = st.session_state["cfg"]
    render_findings_panel(create_engine(cfg["url"]), case_id=cfg["case"], user=cfg["user"],
                          can_make=cfg["make"], can_check=cfg["check"], entitled=cfg["entitled"])


def run(url, case, user, *, make=False, check=False, entitled=True):
    at = AppTest.from_function(page, default_timeout=60)
    at.session_state["cfg"] = dict(url=url, case=case, user=user, make=make, check=check, entitled=entitled)
    return at.run()


def seed(engine, world, review=None):
    with Session(engine) as s:
        fid = svc.create_finding(s, system_actor(), new_finding(world)).finding.finding_id
        svc.commit(s)
    if review:
        with Session(engine) as s:
            svc.triage(s, world.actor(UserRole.AUDIT_CHECKER, world.b1), fid, review, "ok"); svc.commit(s)
    return fid


def labels(at):
    return [b.label for b in at.button]


def test_checker_sees_title_case_severity_review_buttons_and_new_finding_form(engine, world, migrated_pg_url):
    fid = seed(engine, world)
    at = run(migrated_pg_url, world.case_loan, "checker.user", check=True)
    assert not at.exception, at.exception
    table = at.dataframe[0].value
    assert fid in set(table["Finding"]) and set(table["Severity"]) <= {"High"} and "Verified" in set(table["Integrity"])
    assert {"Accepted", "Rejected", "Needs More Evidence"} <= set(labels(at))
    assert "Submit response" not in labels(at)


def test_maker_can_respond_only_to_accepted_findings(engine, world, migrated_pg_url):
    seed(engine, world, review="ACCEPTED")
    at = run(migrated_pg_url, world.case_loan, world.maker_name, make=True)
    assert not at.exception, at.exception
    assert "Submit response" in labels(at)
    assert not {"Accepted", "Rejected", "Close", "Return"} & set(labels(at))     # makers cannot review or close


def test_checker_buttons_drive_the_real_workflow(engine, world, migrated_pg_url):
    fid = seed(engine, world)
    at = run(migrated_pg_url, world.case_loan, "checker.ui", check=True)
    at.text_input(key=f"sf_{fid}_c").set_value("verified against source").run()
    at.button(key=f"sf_{fid}_ACCEPTED").click().run()
    assert not at.exception, at.exception
    with Session(engine) as s:
        row = svc.get_finding(s, world.actor(UserRole.NATIONAL_ADMIN, "HO"), fid).finding
        assert (row.review_status, row.reviewer_id) == ("ACCEPTED", "checker.ui")


def test_creator_cannot_review_own_finding_from_the_ui(engine, world, migrated_pg_url):
    fid = seed(engine, world)
    with Session(engine) as s:                      # make checker.same the creator via a human-created finding
        human = world.actor(UserRole.AUDIT_CHECKER, world.b1, user_id="checker.same")
        fid = svc.create_finding(s, human, new_finding(world, description="human made")).finding.finding_id
        svc.commit(s)
    at = run(migrated_pg_url, world.case_loan, "checker.same", check=True)
    at.text_input(key=f"sf_{fid}_c").set_value("self approve").run()
    at.button(key=f"sf_{fid}_ACCEPTED").click().run()
    assert at.error and "different person" in at.error[0].value
    with Session(engine) as s:
        assert svc.get_finding(s, world.actor(UserRole.NATIONAL_ADMIN, "HO"), fid).finding.review_status == "PENDING_HUMAN_REVIEW"


def test_user_without_case_entitlement_sees_nothing(engine, world, migrated_pg_url):
    seed(engine, world)
    at = run(migrated_pg_url, world.case_loan, "stranger.user", make=True, entitled=False)
    assert not at.exception
    assert at.warning and "do not have access" in at.warning[0].value
    assert not at.dataframe and not at.button


def test_schema_readiness_check(migrated_pg_url, pg_url):
    from sqlalchemy import create_engine, text
    from src.findings.ui_panel import structured_schema_ready

    assert structured_schema_ready(create_engine(migrated_pg_url)) is True
    plain = create_engine(pg_url)            # empty scratch database: no tables yet
    assert structured_schema_ready(plain) is False
    with plain.begin() as c:                 # legacy audit_findings without the new columns
        c.execute(text("CREATE TABLE audit_findings (finding_id text primary key)"))
    assert structured_schema_ready(plain) is False
