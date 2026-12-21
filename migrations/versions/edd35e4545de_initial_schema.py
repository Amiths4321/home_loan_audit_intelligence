"""Bridge from the canonical baseline to the feature migrations.

Revision ID: edd35e4545de
Revises: 2aec94a3fd93
"""
from typing import Sequence, Union

from alembic import op

revision: str = "edd35e4545de"
down_revision: Union[str, Sequence[str], None] = "2aec94a3fd93"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
