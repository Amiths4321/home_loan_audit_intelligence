from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.orm import sessionmaker

from src.db.base import Base
from src.db.models import (
    BackgroundJob, Branch, JobOutbox, LoanDocument, LoanRecord,
)
import src.workers.outbox_publisher as publisher


@pytest.fixture
def outbox_db(monkeypatch, pg_engine):
    engine = pg_engine

    Base.metadata.create_all(engine)

    factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(publisher, "get_session_factory", lambda: factory)

    with factory.begin() as db:
        db.add(Branch(branch_id="BR001", branch_name="Mumbai", state="Maharashtra",
                      region_id="REG_WEST", zone_id="ZONE_WEST"))
        db.flush()
        db.add(LoanRecord(loan_id="LN001", branch_id="BR001", loan_status="SANCTIONED"))
        db.flush()
        db.add(LoanDocument(document_id="doc-1", loan_id="LN001", branch_id="BR001",
                            filename="doc-1.pdf", storage_key="test/doc-1.pdf",
                            sha256="a" * 64, size_bytes=100, uploaded_by="test"))
        db.flush()
        db.add(BackgroundJob(
            job_id="job-1",
            document_id="doc-1",
            job_type="OCR",
        ))
        db.flush()
        db.add(JobOutbox(
            outbox_id="outbox-1",
            job_id="job-1",
            event_type="DOCUMENT_PROCESSING",
            payload={
                "job_id": "job-1",
                "document_id": "doc-1",
                "storage_key": "test/doc-1.pdf",
            },
        ))

    yield factory
    engine.dispose()


def test_successful_publish(outbox_db, monkeypatch):
    calls = []
    monkeypatch.setattr(
        publisher.process_document_ocr,
        "apply_async",
        lambda **kwargs: calls.append(kwargs),
    )

    assert publisher.publish_pending_jobs() == 1

    with outbox_db() as db:
        row = db.get(JobOutbox, "outbox-1")
        assert row.published_at is not None
        assert row.lease_until is None
        assert row.publish_attempts == 1

    assert len(calls) == 1


def test_expired_lease_is_reclaimed(outbox_db, monkeypatch):
    with outbox_db.begin() as db:
        row = db.get(JobOutbox, "outbox-1")
        row.lease_until = datetime.now(timezone.utc) - timedelta(minutes=5)

    monkeypatch.setattr(
        publisher.process_document_ocr,
        "apply_async",
        lambda **kwargs: None,
    )

    assert publisher.publish_pending_jobs() == 1


def test_active_lease_is_not_reclaimed(outbox_db, monkeypatch):
    with outbox_db.begin() as db:
        row = db.get(JobOutbox, "outbox-1")
        row.lease_until = datetime.now(timezone.utc) + timedelta(minutes=5)

    calls = []
    monkeypatch.setattr(
        publisher.process_document_ocr,
        "apply_async",
        lambda **kwargs: calls.append(kwargs),
    )

    assert publisher.publish_pending_jobs() == 0
    assert calls == []


def test_failed_publish_releases_lease(outbox_db, monkeypatch):
    def fail_publish(**kwargs):
        raise RuntimeError("Simulated broker failure")

    monkeypatch.setattr(
        publisher.process_document_ocr,
        "apply_async",
        fail_publish,
    )

    assert publisher.publish_pending_jobs() == 0

    with outbox_db() as db:
        row = db.get(JobOutbox, "outbox-1")
        assert row.published_at is None
        assert row.lease_until is None
        assert row.publish_attempts == 1

def test_max_publish_attempts_are_not_reclaimed(outbox_db, monkeypatch):
    with outbox_db.begin() as db:
        row = db.get(JobOutbox, "outbox-1")
        row.publish_attempts = publisher.MAX_PUBLISH_ATTEMPTS
        row.lease_until = None

    calls = []
    monkeypatch.setattr(
        publisher.process_document_ocr,
        "apply_async",
        lambda **kwargs: calls.append(kwargs),
    )

    assert publisher.publish_pending_jobs() == 0
    assert calls == []

