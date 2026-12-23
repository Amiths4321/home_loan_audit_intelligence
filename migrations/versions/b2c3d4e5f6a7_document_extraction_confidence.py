"""Stage 2: store extraction confidence per case, document and field

Revision ID: b2c3d4e5f6a7
Revises: a7c3e91d2b44

Additive only: creates one table and changes no existing table or row.
The case_id is not a foreign key because the migrator role may not reference audit_cases.
Rows are upserted when a document is re-analysed; the table is not append-only because
it holds the current extraction state, not an audit decision. Downgrade refuses while
rows exist.
"""
import sqlalchemy as sa
from alembic import op

revision = "b2c3d4e5f6a7"
down_revision = "a7c3e91d2b44"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "document_extraction_confidence",
        sa.Column("case_id", sa.Text, nullable=False),  # no FK: audit_cases is owned by postgres; the migrator cannot reference it
        sa.Column("document_id", sa.String(80), nullable=False),
        sa.Column("field_name", sa.String(200), nullable=False),
        sa.Column("extracted_value", sa.Text, nullable=True),
        sa.Column("page", sa.Integer, nullable=True),
        sa.Column("confidence", sa.Numeric(4, 3), nullable=True),
        sa.Column("band", sa.String(10), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("case_id", "document_id", "field_name", name="pk_document_extraction_confidence"),
        sa.CheckConstraint("confidence IS NULL OR (confidence >= 0 AND confidence <= 1)",
                           name="ck_extraction_confidence_range"),
        sa.CheckConstraint("band IN ('HIGH','MEDIUM','LOW','NONE')", name="ck_extraction_confidence_band"),
        sa.CheckConstraint("(confidence IS NULL) = (band = 'NONE')", name="ck_extraction_band_matches"),
        sa.CheckConstraint("btrim(document_id) <> '' AND btrim(field_name) <> ''",
                           name="ck_extraction_confidence_keys"),
    )
    op.create_index("ix_extraction_confidence_case", "document_extraction_confidence", ["case_id"])
    # The application role may read and write these rows; it cannot change the schema.
    op.execute(
        "DO $$ BEGIN IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'heron_app') THEN "
        "GRANT SELECT, INSERT, UPDATE, DELETE ON document_extraction_confidence TO heron_app; "
        "END IF; END $$;"
    )


def downgrade() -> None:
    conn = op.get_bind()
    count = conn.execute(sa.text("SELECT count(*) FROM document_extraction_confidence")).scalar()
    if count:
        raise RuntimeError(f"Downgrade refused: document_extraction_confidence holds {count} row(s).")
    op.drop_table("document_extraction_confidence")
