
"""Crash-recoverable publisher for the transactional job outbox."""

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import or_, select

from src.db.models import JobOutbox
from src.db.session import get_session_factory
from src.workers.tasks import process_document_ocr

logger = logging.getLogger(__name__)

LEASE_SECONDS = 120
MAX_PUBLISH_ATTEMPTS = 10


def publish_pending_jobs(limit: int = 50) -> int:
    """Publish pending outbox events and recover expired claims."""

    if limit < 1:
        return 0

    session_factory = get_session_factory()
    now = datetime.now(timezone.utc)
    lease_expiry = now + timedelta(seconds=LEASE_SECONDS)

    claimed = []

    # Claim rows in a short database transaction.
    with session_factory.begin() as db:
        rows = db.execute(
            select(JobOutbox)
            .where(
                JobOutbox.published_at.is_(None),
                JobOutbox.publish_attempts < MAX_PUBLISH_ATTEMPTS,
                or_(
                    JobOutbox.lease_until.is_(None),
                    JobOutbox.lease_until < now,
                ),
            )
            .order_by(JobOutbox.created_at)
            .limit(limit)
            .with_for_update(skip_locked=True)
        ).scalars().all()

        for row in rows:
            row.claimed_at = now
            row.lease_until = lease_expiry
            row.publish_attempts += 1

            claimed.append({
                "outbox_id": row.outbox_id,
                "job_id": row.job_id,
                "payload": dict(row.payload or {}),
                "attempt": row.publish_attempts,
            })

    # Publish outside the database transaction.
    published = 0

    for item in claimed:
        payload = item["payload"]

        try:
            required = ("job_id", "document_id", "storage_key")

            if any(not payload.get(key) for key in required):
                raise ValueError("Outbox payload is missing required fields")

            process_document_ocr.apply_async(
                kwargs={
                    "document_id": payload["document_id"],
                    "storage_key": payload["storage_key"],
                    "request_id": payload.get("request_id", "unknown"),
                    "job_id": item["job_id"],
                },
                task_id=item["job_id"],
            )

            # Mark published only if this publisher still owns the lease.
            with session_factory.begin() as db:
                row = db.execute(
                    select(JobOutbox)
                    .where(
                        JobOutbox.outbox_id == item["outbox_id"],
                        JobOutbox.published_at.is_(None),
                        JobOutbox.claimed_at == now,
                    )
                    .with_for_update()
                ).scalar_one_or_none()

                if row is not None:
                    row.published_at = datetime.now(timezone.utc)
                    row.lease_until = None
                    published += 1

        except Exception:
            logger.exception(
                "Outbox publish failed: outbox_id=%s job_id=%s attempt=%s",
                item["outbox_id"],
                item["job_id"],
                item["attempt"],
            )

            # Release this claim for a later retry.
            with session_factory.begin() as db:
                row = db.execute(
                    select(JobOutbox)
                    .where(
                        JobOutbox.outbox_id == item["outbox_id"],
                        JobOutbox.published_at.is_(None),
                        JobOutbox.claimed_at == now,
                    )
                    .with_for_update()
                ).scalar_one_or_none()

                if row is not None:
                    row.lease_until = None

    return published
