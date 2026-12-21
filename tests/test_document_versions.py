"""Version comparison, duplicate protection, concurrency and immutability (real PostgreSQL)."""
import io
import threading

import psycopg
import pytest
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate

import heron_pg
import src.db.models  # noqa: F401
from src.db.base import Base
from src.documents import version_compare as vc

STY = getSampleStyleSheet()["Normal"]


def pdf(*pages):
    buf, story = io.BytesIO(), []
    for i, t in enumerate(pages):
        story.append(Paragraph(t, STY))
        if i < len(pages) - 1:
            story.append(PageBreak())
    SimpleDocTemplate(buf).build(story)
    return buf.getvalue()


LONG = "The facility is repayable in equated monthly instalments as set out in the schedule. "


def test_identical_versions():
    a = pdf(LONG)
    r = vc.compare_versions(a, bytes(a))
    assert r.identical and r.page_changes == () and r.reliable


def test_changed_added_removed_pages():
    old = pdf(LONG + "EMI is INR 52,069.", LONG + "second page")
    new = pdf(LONG + "EMI is INR 60,000.", LONG + "second page", LONG + "third page")
    r = vc.compare_versions(old, new)
    assert not r.identical and r.old_pages == 2 and r.new_pages == 3
    assert [(c.page, c.change) for c in r.page_changes] == [(1, "CHANGED"), (3, "ADDED")]
    assert any("60,000" in line for line in r.page_changes[0].diff)
    assert [(c.page, c.change) for c in vc.compare_versions(new, old).page_changes] == [(1, "CHANGED"), (3, "REMOVED")]


def test_unreadable_version_is_not_reported_unchanged():
    r = vc.compare_versions(pdf(LONG), b"%PDF-1.7\n" + b"\x00junk" * 40)
    assert not r.identical and not r.reliable and r.page_changes == ()


def test_inputs_not_modified():
    a, b = pdf(LONG), pdf(LONG + "x")
    ca, cb = bytes(a), bytes(b)
    vc.compare_versions(a, b)
    assert (a, b) == (ca, cb)


@pytest.fixture
def conn(pg_url, pg_engine):
    Base.metadata.create_all(pg_engine)  # ORM tables (audit_events) the workflow schema builds on
    c = heron_pg.connect(pg_url.replace("+psycopg", ""))
    heron_pg.apply_schema(c)
    c.commit()
    yield c
    c.close()


def insert(url, case, name, h):
    c = psycopg.connect(url.replace("+psycopg", ""))
    cur = c.execute(
        "INSERT INTO case_document_versions (case_id, document_name, content_hash, stored_path, uploaded_by, uploaded_at) "
        "VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (case_id, document_name, content_hash) DO NOTHING",
        (case, name, h, "/x", "alice", "2026-12-15T00:00:00"))
    c.commit(); n = cur.rowcount; c.close()
    return n


def test_concurrent_identical_uploads_create_exactly_one_version(pg_url, conn):
    results = []
    barrier = threading.Barrier(12)

    def worker():
        barrier.wait()
        results.append(insert(pg_url, "CASE-1", "agreement.pdf", "a" * 64))

    threads = [threading.Thread(target=worker) for _ in range(12)]
    [t.start() for t in threads]; [t.join() for t in threads]
    assert sorted(results) == [0] * 11 + [1]
    assert conn.execute("SELECT count(*) FROM case_document_versions").fetchone()[0] == 1


def test_concurrent_distinct_versions_all_kept_with_unique_ids(pg_url, conn):
    barrier = threading.Barrier(8)

    def worker(i):
        barrier.wait()
        insert(pg_url, "CASE-2", "agreement.pdf", f"{i:064d}")

    ts = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
    [t.start() for t in ts]; [t.join() for t in ts]
    rows = conn.execute("SELECT version_id FROM case_document_versions WHERE case_id='CASE-2'").fetchall()
    assert len(rows) == 8 and len({r[0] for r in rows}) == 8


def test_same_hash_different_document_or_case_is_a_separate_version(pg_url, conn):
    insert(pg_url, "C1", "a.pdf", "b" * 64); insert(pg_url, "C1", "b.pdf", "b" * 64); insert(pg_url, "C2", "a.pdf", "b" * 64)
    assert conn.execute("SELECT count(*) FROM case_document_versions").fetchone()[0] == 3


def test_version_history_cannot_be_changed_or_deleted(pg_url, conn):
    insert(pg_url, "C9", "a.pdf", "c" * 64)
    for sql in ("UPDATE case_document_versions SET stored_path='/evil' WHERE case_id='C9'",
                "DELETE FROM case_document_versions WHERE case_id='C9'"):
        with pytest.raises(psycopg.errors.RaiseException):
            conn.execute(sql)
        conn.rollback()
    assert conn.execute("SELECT stored_path FROM case_document_versions WHERE case_id='C9'").fetchone()[0] == "/x"


def test_migration_upgrade_adds_triggers_to_existing_database(pg_url, pg_engine, conn):
    """Run the real revision's upgrade() against a database that lacks the triggers."""
    import importlib

    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    mod = importlib.import_module("migrations.versions.d7a2f4c18e55_protect_document_version_history")
    assert mod.down_revision == "c3d41a7e9b10"
    raw = psycopg.connect(pg_url.replace("+psycopg", ""), autocommit=True)
    for verb in ("update", "delete"):
        raw.execute(f'DROP TRIGGER "keep_case_document_versions_{verb}" ON case_document_versions')
    insert(pg_url, "C1", "a.pdf", "d" * 64)
    raw.execute("UPDATE case_document_versions SET stored_path='/changed'")  # possible before the revision
    with pg_engine.begin() as sa_conn:
        with Operations.context(MigrationContext.configure(sa_conn)):
            mod.upgrade()
            mod.upgrade()  # idempotent
    with pytest.raises(psycopg.errors.RaiseException):
        raw.execute("DELETE FROM case_document_versions")
    with pytest.raises(psycopg.errors.RaiseException):
        raw.execute("UPDATE case_document_versions SET stored_path='/x'")
    assert raw.execute("SELECT count(*) FROM case_document_versions").fetchone()[0] == 1  # data untouched
    raw.close()
