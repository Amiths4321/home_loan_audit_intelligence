
"""add outbox publisher recovery fields

Revision ID: bb389316761f
Revises: 74eccc0eddd4
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "bb389316761f"
down_revision: Union[str, Sequence[str], None] = "74eccc0eddd4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "job_outbox",
        sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "job_outbox",
        sa.Column("lease_until", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "job_outbox",
        sa.Column(
            "publish_attempts",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
    )
    op.create_index(
        "ix_job_outbox_lease_until",
        "job_outbox",
        ["lease_until"],
    )


def downgrade() -> None:
    op.drop_index("ix_job_outbox_lease_until", table_name="job_outbox")
    op.drop_column("job_outbox", "publish_attempts")
    op.drop_column("job_outbox", "lease_until")
    op.drop_column("job_outbox", "claimed_at")
