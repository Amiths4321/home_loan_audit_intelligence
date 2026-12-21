import hashlib
from collections import Counter
from datetime import datetime, timezone

import pandas as pd
from sqlalchemy import (
    BigInteger,
    Column,
    MetaData,
    String,
    Table,
    Text,
    insert,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import insert as pg_insert

from src.db.session import get_engine

metadata = MetaData()

finding_reviews = Table(
    "finding_reviews",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("finding_key", String(512), nullable=False, unique=True),
    Column("loan_id", Text),
    Column("rule_id", Text),
    Column("severity", String(50)),
    Column("description", Text),
    Column("status", String(50), nullable=False, server_default="OPEN"),
    Column("reviewer", Text),
    Column("comments", Text),
    Column("updated_at", String(64), nullable=False),
)

review_history = Table(
    "review_history",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("finding_key", String(512), nullable=False),
    Column("old_status", String(50)),
    Column("new_status", String(50), nullable=False),
    Column("reviewer", Text),
    Column("comments", Text),
    Column("changed_at", String(64), nullable=False),
)

STATUSES = {
    "OPEN",
    "ACCEPTED",
    "REJECTED",
    "NEEDS_MORE_EVIDENCE",
}


def engine():
    """Shared application engine (created lazily, never at import time)."""
    return get_engine()


def initialize_db():
    metadata.create_all(engine())


def make_finding_key(loan_id, rule_id, description, occurrence=0):
    """Stable key: unchanged when findings are re-run or re-ordered."""
    digest = hashlib.sha256(
        f"{description}".strip().casefold().encode("utf-8")
    ).hexdigest()[:12]
    return f"{loan_id}|{rule_id}|{digest}|{occurrence}"


def sync_findings(findings_df):
    initialize_db()

    now = datetime.now(timezone.utc).isoformat()

    seen = Counter()
    with engine().begin() as conn:
        for _, row in findings_df.reset_index(drop=True).iterrows():
            loan_id = str(row.get("loan_id", ""))
            rule_id = str(row.get("rule_id", ""))
            description = str(row.get("description", row.get("finding", "")))
            severity = str(row.get("severity", ""))

            base = (loan_id, rule_id, description)
            finding_key = make_finding_key(*base, seen[base])
            seen[base] += 1

            stmt = (
                pg_insert(finding_reviews)
                .values(
                    finding_key=finding_key,
                    loan_id=loan_id,
                    rule_id=rule_id,
                    severity=severity,
                    description=description,
                    status="OPEN",
                    updated_at=now,
                )
                .on_conflict_do_nothing(index_elements=["finding_key"])
            )

            conn.execute(stmt)


def get_reviews():
    initialize_db()

    with engine().connect() as conn:
        result = conn.execute(
            select(finding_reviews).order_by(finding_reviews.c.updated_at.desc())
        )

        return pd.DataFrame(result.mappings().all())


def update_review(finding_key, new_status, reviewer, comments):
    if new_status not in STATUSES:
        raise ValueError("Invalid review status")

    if not reviewer or not reviewer.strip():
        raise ValueError("Reviewer identity is required")

    reviewer = reviewer.strip()
    comments = (comments or "").strip()
    now = datetime.now(timezone.utc).isoformat()

    with engine().begin() as conn:
        current = conn.execute(
            select(finding_reviews.c.status)
            .where(finding_reviews.c.finding_key == finding_key)
            .with_for_update()
        ).first()

        if current is None:
            raise ValueError("Finding not found")

        old_status = current.status

        conn.execute(
            update(finding_reviews)
            .where(finding_reviews.c.finding_key == finding_key)
            .values(
                status=new_status,
                reviewer=reviewer,
                comments=comments,
                updated_at=now,
            )
        )

        conn.execute(
            insert(review_history).values(
                finding_key=finding_key,
                old_status=old_status,
                new_status=new_status,
                reviewer=reviewer,
                comments=comments,
                changed_at=now,
            )
        )


def get_history(finding_key):
    initialize_db()

    with engine().connect() as conn:
        result = conn.execute(
            select(
                review_history.c.old_status,
                review_history.c.new_status,
                review_history.c.reviewer,
                review_history.c.comments,
                review_history.c.changed_at,
            )
            .where(review_history.c.finding_key == finding_key)
            .order_by(review_history.c.id.desc())
        )

        return pd.DataFrame(result.mappings().all())
