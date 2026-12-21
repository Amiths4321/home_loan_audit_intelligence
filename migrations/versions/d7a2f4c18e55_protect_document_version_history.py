"""make document version history immutable

Revision ID: d7a2f4c18e55
Revises: c3d41a7e9b10

case_document_versions records every uploaded version of a case document. Rows
must never be changed or removed (only appended); this adds the same
prevent_history_mutation triggers that already protect audit_events and
report_versions. Additive and idempotent; no data is touched.
"""
from alembic import op

revision = "d7a2f4c18e55"
down_revision = "c3d41a7e9b10"
branch_labels = None
depends_on = None


def upgrade():
    for verb in ("UPDATE", "DELETE"):
        name = f"keep_case_document_versions_{verb.lower()}"
        op.execute(f'DROP TRIGGER IF EXISTS "{name}" ON "case_document_versions"')
        op.execute(
            f'CREATE TRIGGER "{name}" BEFORE {verb} ON "case_document_versions" '
            "FOR EACH ROW EXECUTE FUNCTION prevent_history_mutation()"
        )


def downgrade():
    for verb in ("update", "delete"):
        op.execute(f'DROP TRIGGER IF EXISTS "keep_case_document_versions_{verb}" ON "case_document_versions"')
