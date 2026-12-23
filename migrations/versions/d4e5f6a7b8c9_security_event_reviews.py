"""Stage 5: reviewer decisions on security events (append-only)

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8

Additive only. A review points at an existing audit event and records who reviewed it,
when, and why. Rows cannot be updated or deleted (trigger, same as other evidence tables).
The audit_events table itself is not changed. Downgrade refuses while reviews exist.
"""
import sqlalchemy as sa
from alembic import op

revision = "d4e5f6a7b8c9"
down_revision = "c3d4e5f6a7b8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "security_event_reviews",
        sa.Column("review_id", sa.String(36), primary_key=True),
        sa.Column("event_id", sa.String(36), nullable=False),
        sa.Column("reviewer_id", sa.String(120), nullable=False),
        sa.Column("decision", sa.String(20), nullable=False),
        sa.Column("reason", sa.Text, nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("decision IN ('REVIEWED','NEEDS_FOLLOW_UP')", name="ck_security_review_decision"),
        sa.CheckConstraint("btrim(reason) <> ''", name="ck_security_review_reason"),
        sa.CheckConstraint("btrim(reviewer_id) <> ''", name="ck_security_review_reviewer"),
    )
    op.create_index("ix_security_event_reviews_event", "security_event_reviews", ["event_id"])
    op.execute(
        "CREATE TRIGGER trg_security_event_reviews_append_only BEFORE UPDATE OR DELETE "
        "ON security_event_reviews FOR EACH ROW EXECUTE FUNCTION heron_block_change();"
    )
    op.execute(
        "DO $$ BEGIN IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'heron_app') THEN "
        "GRANT SELECT, INSERT ON security_event_reviews TO heron_app; END IF; END $$;"
    )


def downgrade() -> None:
    conn = op.get_bind()
    count = conn.execute(sa.text("SELECT count(*) FROM security_event_reviews")).scalar()
    if count:
        raise RuntimeError(f"Downgrade refused: security_event_reviews holds {count} review(s).")
    op.drop_table("security_event_reviews")
