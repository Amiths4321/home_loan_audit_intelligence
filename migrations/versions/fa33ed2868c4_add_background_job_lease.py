"""add background job lease

Revision ID: fa33ed2868c4
Revises: bb389316761f
"""

from alembic import op
import sqlalchemy as sa

revision = "fa33ed2868c4"
down_revision = "bb389316761f"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "background_jobs",
        sa.Column("lease_until", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_background_jobs_lease_until",
        "background_jobs",
        ["lease_until"],
    )


def downgrade():
    op.drop_index(
        "ix_background_jobs_lease_until",
        table_name="background_jobs",
    )
    op.drop_column("background_jobs", "lease_until")