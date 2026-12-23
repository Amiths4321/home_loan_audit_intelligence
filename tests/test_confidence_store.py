"""Stage 2 confidence storage: upsert, bands, and database constraints (live test DB only)."""
import os
import uuid

import pytest

from src.documents.confidence_store import load_confidence, save_confidence

TEST_URL = os.environ.get("ENTERPRISE_TEST_DATABASE_URL", "")
live = pytest.mark.skipif(not TEST_URL, reason="ENTERPRISE_TEST_DATABASE_URL not set")


@pytest.fixture
def conn():
    psycopg = pytest.importorskip("psycopg")
    if "heronidp_migrated" in TEST_URL:
        pytest.fail("Refusing to run confidence tests against the demo database.")
    c = psycopg.connect(TEST_URL.replace("postgresql+psycopg://", "postgresql://", 1))
    try:
        yield c
    finally:
        c.rollback()
        c.close()


def _case(conn):
    case_id = f"CONF-{uuid.uuid4().hex[:8]}"
    with conn.cursor() as cur:
        cur.execute("INSERT INTO audit_cases (case_id, status) VALUES (%s, 'Draft')", (case_id,))
    return case_id


@live
def test_bands_are_stored_with_each_value(conn):
    case_id = _case(conn)
    written = save_confidence(conn, case_id, [
        {"document_id": "doc-1", "field_name": "Borrower", "value": "A B", "page": 1, "confidence": 0.95},
        {"document_id": "doc-1", "field_name": "Rate", "value": "9.1%", "page": 2, "confidence": 0.7},
        {"document_id": "doc-1", "field_name": "Tenure", "value": "", "page": None, "confidence": 0.2},
        {"document_id": "doc-1", "field_name": "Salary", "value": None, "page": None, "confidence": None},
    ])
    assert written == 4
    rows = {r["field_name"]: r for r in load_confidence(conn, case_id)}
    assert rows["Borrower"]["band"] == "HIGH"
    assert rows["Rate"]["band"] == "MEDIUM"
    assert rows["Tenure"]["band"] == "LOW"
    assert rows["Salary"]["band"] == "NONE"
    assert rows["Salary"]["confidence"] is None


@live
def test_reanalysis_overwrites_instead_of_duplicating(conn):
    case_id = _case(conn)
    save_confidence(conn, case_id, [{"document_id": "d", "field_name": "Rate", "value": "9", "page": 1,
                                     "confidence": 0.5}])
    save_confidence(conn, case_id, [{"document_id": "d", "field_name": "Rate", "value": "9.5", "page": 1,
                                     "confidence": 0.9}])
    rows = load_confidence(conn, case_id)
    assert len(rows) == 1
    assert rows[0]["value"] == "9.5" and rows[0]["band"] == "HIGH"


@live
def test_database_refuses_a_band_that_contradicts_the_confidence(conn):
    import psycopg

    case_id = _case(conn)
    with pytest.raises(psycopg.errors.CheckViolation):
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO document_extraction_confidence (case_id, document_id, field_name, confidence, band) "
                "VALUES (%s, 'd', 'f', 0.9, 'NONE')", (case_id,))


@live
def test_database_refuses_confidence_outside_zero_to_one(conn):
    import psycopg

    case_id = _case(conn)
    with pytest.raises(psycopg.errors.CheckViolation):
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO document_extraction_confidence (case_id, document_id, field_name, confidence, band) "
                "VALUES (%s, 'd', 'f', 1.5, 'HIGH')", (case_id,))


@live
def test_repeated_field_in_one_save_keeps_the_last_value(conn):
    case_id = _case(conn)
    written = save_confidence(conn, case_id, [
        {"document_id": "d", "field_name": "Rate", "value": "9", "page": 1, "confidence": 0.3},
        {"document_id": "d", "field_name": "Rate", "value": "9.2", "page": 1, "confidence": 0.9},
    ])
    assert written == 1
    rows = load_confidence(conn, case_id)
    assert rows[0]["value"] == "9.2" and rows[0]["band"] == "HIGH"


@live
def test_evidence_excerpt_is_stored_and_reloaded(conn):
    case_id = _case(conn)
    save_confidence(conn, case_id, [{"document_id": "d", "field_name": "Rate", "value": "9.2", "page": 2,
                                     "confidence": 0.9, "evidence": "  Rate of interest 9.2% p.a.  "}])
    assert load_confidence(conn, case_id)[0]["evidence"] == "Rate of interest 9.2% p.a."
