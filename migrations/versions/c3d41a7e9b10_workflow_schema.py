"""workflow schema (audit cases, reviews, events, report versions, triggers)

Revision ID: c3d41a7e9b10
Revises: fa33ed2868c4

The Streamlit workflow tables used to be created by the app at startup. They are
now owned by migrations so the runtime role needs no DDL rights. The logic lives
in heron_pg.apply_schema() and is idempotent, so this is safe on databases that
already have these tables.
"""

import heron_pg
from alembic import op

revision = "c3d41a7e9b10"
down_revision = "fa33ed2868c4"
branch_labels = None
depends_on = None


def upgrade():
    if op.get_context().as_sql:
        # `alembic upgrade --sql` must never touch a database: emit a marker only.
        op.execute("-- c3d41a7e9b10: workflow tables are applied by heron_pg.apply_schema() (see heron_pg.py)")
        return
    url = op.get_context().config.get_main_option("sqlalchemy.url")
    url = url.replace("%%", "%").replace("postgresql+psycopg://", "postgresql://", 1)
    # Separate connection: apply_schema() commits as it goes (versioned DDL).
    conn = heron_pg.connect(url)
    try:
        heron_pg.apply_schema(conn)
    finally:
        conn.close()


def downgrade():
    raise NotImplementedError(
        "Workflow tables hold audit evidence; restore from backup instead."
    )
