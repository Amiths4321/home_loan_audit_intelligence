"""Case-level duplicate links (live test database only)."""
import os
import uuid

import pytest

from src.documents.duplicate_store import load_duplicate_links, save_duplicate_links
from src.documents.intelligence import DuplicatePair, duplicate_pairs

TEST_URL = os.environ.get("ENTERPRISE_TEST_DATABASE_URL", "")
live = pytest.mark.skipif(not TEST_URL, reason="ENTERPRISE_TEST_DATABASE_URL not set")
H = "c" * 64


@pytest.fixture
def conn():
    psycopg = pytest.importorskip("psycopg")
    if "heronidp_migrated" in TEST_URL:
        pytest.fail("Refusing to run duplicate-link tests against the demo database.")
    c = psycopg.connect(TEST_URL.replace("postgresql+psycopg://", "postgresql://", 1))
    try:
        yield c
    finally:
        c.rollback()
        c.close()


def _case():
    return f"DUP-{uuid.uuid4().hex[:8]}"


@live
def test_pairs_are_saved_once_per_case(conn):
    case_id = _case()
    pairs = duplicate_pairs({"dup-a.pdf": H, "dup-b.pdf": H, "dup-c.pdf": H})
    assert save_duplicate_links(conn, case_id, pairs) == 2
    assert save_duplicate_links(conn, case_id, pairs) == 0
    assert [(p.document_id, p.duplicate_of_document_id) for p in load_duplicate_links(conn, case_id)] == [
        ("dup-b.pdf", "dup-a.pdf"), ("dup-c.pdf", "dup-a.pdf")]


@live
def test_the_same_pair_can_be_recorded_in_two_cases(conn):
    pairs = [DuplicatePair("same-x.pdf", "same-y.pdf", H)]
    assert save_duplicate_links(conn, _case(), pairs) == 1
    assert save_duplicate_links(conn, _case(), pairs) == 1


@live
def test_a_case_is_required(conn):
    with pytest.raises(ValueError):
        save_duplicate_links(conn, "  ", [DuplicatePair("a.pdf", "b.pdf", H)])


@live
def test_self_link_is_refused_by_the_database(conn):
    import psycopg

    with pytest.raises(psycopg.errors.CheckViolation):
        save_duplicate_links(conn, _case(), [DuplicatePair("same.pdf", "same.pdf", H)])
