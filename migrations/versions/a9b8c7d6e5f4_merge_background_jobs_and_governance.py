"""Merge the two migration heads: background jobs/outbox and governance tables.

Revision ID: a9b8c7d6e5f4
Revises: 74eccc0eddd4, e5f6a7b8c9d0

Merge only. No DDL and no data change. It exists so that `alembic upgrade head` has a single head.
"""

revision = "a9b8c7d6e5f4"
down_revision = ("74eccc0eddd4", "e5f6a7b8c9d0")
branch_labels = None
depends_on = None


def upgrade():
    pass


def downgrade():
    pass
