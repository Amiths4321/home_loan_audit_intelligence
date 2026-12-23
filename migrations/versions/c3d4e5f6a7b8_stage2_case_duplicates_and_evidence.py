"""Stage 2: case-level duplicate links and evidence excerpts

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7

Additive only.
* case_duplicate_links: duplicate-file pairs recorded per case. The older table
  document_duplicate_links is owned by postgres, which this migration cannot alter, so
  the case-keyed table is new and leaves the old one as it is.
* document_extraction_confidence.evidence_excerpt: the source text a value was read from.

Downgrade refuses while either new table or column holds data.
"""
import sqlalchemy as sa
from alembic import op

revision = "c3d4e5f6a7b8"
down_revision = "b2c3d4e5f6a7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "case_duplicate_links",
        sa.Column("case_id", sa.Text, nullable=False),
        sa.Column("document_id", sa.String(80), nullable=False),
        sa.Column("duplicate_of_document_id", sa.String(80), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("case_id", "document_id", "duplicate_of_document_id",
                                name="pk_case_duplicate_links"),
        sa.CheckConstraint("document_id <> duplicate_of_document_id", name="ck_case_duplicate_not_self"),
        sa.CheckConstraint("length(sha256) = 64", name="ck_case_duplicate_sha256_len"),
    )
    op.execute(
        "DO $$ BEGIN IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'heron_app') THEN "
        "GRANT SELECT, INSERT, DELETE ON case_duplicate_links TO heron_app; END IF; END $$;"
    )
    op.add_column("document_extraction_confidence",
                  sa.Column("evidence_excerpt", sa.Text, nullable=True))


def downgrade() -> None:
    conn = op.get_bind()
    count = conn.execute(sa.text("SELECT count(*) FROM case_duplicate_links")).scalar()
    if count:
        raise RuntimeError(f"Downgrade refused: case_duplicate_links holds {count} row(s).")
    filled = conn.execute(sa.text(
        "SELECT count(*) FROM document_extraction_confidence WHERE evidence_excerpt IS NOT NULL")).scalar()
    if filled:
        raise RuntimeError(f"Downgrade refused: {filled} evidence excerpt(s) recorded.")
    op.drop_column("document_extraction_confidence", "evidence_excerpt")
    op.drop_table("case_duplicate_links")
