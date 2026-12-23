"""Approved governance tables: regulatory rule approvals, consent, notice versions, audit-run steps,
draft approvals, saved reports.

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9

Additive only. Every table is append-only (heron_block_change trigger): no UPDATE or DELETE.
The application role gets SELECT and INSERT only. audit_run_steps has no foreign key to audit_runs,
because the existing audit_runs key type is not confirmed in this migration; the link is by run id.
Downgrade refuses while any table holds rows.
"""
import sqlalchemy as sa
from alembic import op

revision = "e5f6a7b8c9d0"
down_revision = "d4e5f6a7b8c9"
branch_labels = None
depends_on = None

TABLES = ("regulatory_rule_approvals", "consent_events", "notice_versions", "audit_run_steps",
          "draft_approvals", "saved_reports")


def _append_only(table: str) -> None:
    op.execute(f"CREATE TRIGGER trg_{table}_append_only BEFORE UPDATE OR DELETE ON {table} "
               f"FOR EACH ROW EXECUTE FUNCTION heron_block_change();")


def _grant_app(table: str) -> None:
    op.execute(f"DO $$ BEGIN IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'heron_app') THEN "
               f"GRANT SELECT, INSERT ON {table} TO heron_app; END IF; END $$;")


def upgrade() -> None:
    op.create_table(
        "regulatory_rule_approvals",
        sa.Column("approval_id", sa.String(36), primary_key=True),
        sa.Column("rule_id", sa.String(20), nullable=False),
        sa.Column("rule_version", sa.String(20), nullable=False),
        sa.Column("source_document_ref", sa.Text, nullable=False),
        sa.Column("source_url", sa.Text, nullable=False),
        sa.Column("source_checked_on", sa.Date, nullable=False),
        sa.Column("approver_user_id", sa.String(120), nullable=False),
        sa.Column("approver_role", sa.String(60), nullable=False),
        sa.Column("decision", sa.String(20), nullable=False),
        sa.Column("previous_status", sa.String(20), nullable=False),
        sa.Column("new_status", sa.String(20), nullable=False),
        sa.Column("effective_date", sa.Date, nullable=True),
        sa.Column("rationale", sa.Text, nullable=False),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("decision IN ('ACTIVATE','KEEP_VERIFY','DEACTIVATE','SUPERSEDE','REJECT')",
                           name="ck_reg_approval_decision"),
        sa.CheckConstraint("previous_status IN ('ACTIVE','DRAFT','VERIFY','SUPERSEDED') AND "
                           "new_status IN ('ACTIVE','DRAFT','VERIFY','SUPERSEDED')", name="ck_reg_approval_status"),
        sa.CheckConstraint("length(btrim(rationale)) >= 20", name="ck_reg_approval_rationale"),
        sa.CheckConstraint("btrim(approver_user_id) <> ''", name="ck_reg_approval_approver"),
        sa.CheckConstraint("decision <> 'ACTIVATE' OR (effective_date IS NOT NULL AND new_status = 'ACTIVE')",
                           name="ck_reg_approval_activate"),
        sa.CheckConstraint("source_checked_on <= CURRENT_DATE", name="ck_reg_approval_checked_not_future"),
    )
    op.create_index("ix_reg_approvals_rule", "regulatory_rule_approvals", ["rule_id", "rule_version", "approved_at"])

    op.create_table(
        "consent_events",
        sa.Column("event_id", sa.String(36), primary_key=True),
        sa.Column("borrower_hash", sa.String(64), nullable=False),
        sa.Column("purpose", sa.String(40), nullable=False),
        sa.Column("event_type", sa.String(20), nullable=False),
        sa.Column("source", sa.Text, nullable=True),
        sa.Column("notice_version", sa.String(40), nullable=True),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("purpose IN ('LOAN_AUDIT','DOCUMENT_PROCESSING','MODEL_ASSISTANCE')", name="ck_consent_purpose"),
        sa.CheckConstraint("event_type IN ('CONSENT_GRANTED','CONSENT_WITHDRAWN')", name="ck_consent_event_type"),
        sa.CheckConstraint("length(borrower_hash) = 64", name="ck_consent_hash_len"),
        sa.CheckConstraint("event_type <> 'CONSENT_GRANTED' OR (btrim(source) <> '' AND btrim(notice_version) <> '')",
                           name="ck_consent_grant_needs_source_and_notice"),
    )
    op.create_index("ix_consent_borrower_purpose", "consent_events", ["borrower_hash", "purpose", "recorded_at"])

    op.create_table(
        "notice_versions",
        sa.Column("notice_version", sa.String(40), primary_key=True),
        sa.Column("text_sha256", sa.String(64), nullable=False),
        sa.Column("published_on", sa.Date, nullable=False),
        sa.Column("approved_by", sa.String(120), nullable=False),
        sa.CheckConstraint("length(text_sha256) = 64", name="ck_notice_hash_len"),
    )

    op.create_table(
        "audit_run_steps",
        sa.Column("step_id", sa.String(36), primary_key=True),
        sa.Column("run_id", sa.String(36), nullable=False),
        sa.Column("step_name", sa.String(80), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("attempts", sa.Integer, nullable=False),
        sa.Column("input_sha256", sa.String(64), nullable=False),
        sa.Column("output_summary", sa.Text, nullable=True),
        sa.Column("error", sa.Text, nullable=True),
        sa.Column("model_id", sa.String(80), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status IN ('OK','FAILED')", name="ck_run_step_status"),
        sa.CheckConstraint("attempts BETWEEN 1 AND 2", name="ck_run_step_attempts"),
        sa.CheckConstraint("length(input_sha256) = 64", name="ck_run_step_hash_len"),
    )
    op.create_index("ix_run_steps_run", "audit_run_steps", ["run_id", "started_at"])

    op.create_table(
        "draft_approvals",
        sa.Column("approval_id", sa.String(36), primary_key=True),
        sa.Column("draft_kind", sa.String(40), nullable=False),
        sa.Column("loan_reference_masked", sa.String(80), nullable=False),
        sa.Column("text_sha256", sa.String(64), nullable=False),
        sa.Column("approver_user_id", sa.String(120), nullable=False),
        sa.Column("approver_role", sa.String(60), nullable=False),
        sa.Column("rationale", sa.Text, nullable=False),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("length(text_sha256) = 64", name="ck_draft_approval_hash_len"),
        sa.CheckConstraint("length(btrim(rationale)) >= 10", name="ck_draft_approval_rationale"),
        sa.CheckConstraint("btrim(approver_user_id) <> ''", name="ck_draft_approval_approver"),
    )
    op.create_index("ix_draft_approvals_hash", "draft_approvals", ["text_sha256"])

    op.create_table(
        "saved_reports",
        sa.Column("report_sha256", sa.String(64), primary_key=True),
        sa.Column("audit_run_id", sa.String(36), nullable=False),
        sa.Column("loan_reference_masked", sa.String(80), nullable=False),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("body", sa.JSON, nullable=False),
        sa.CheckConstraint("length(report_sha256) = 64", name="ck_saved_report_hash_len"),
    )

    for table in TABLES:
        _append_only(table)
        _grant_app(table)


def downgrade() -> None:
    conn = op.get_bind()
    for table in TABLES:
        count = conn.execute(sa.text(f"SELECT count(*) FROM {table}")).scalar()
        if count:
            raise RuntimeError(f"Downgrade refused: {table} holds {count} row(s); these are audit records.")
    for table in reversed(TABLES):
        op.drop_table(table)
