"""enterprise enhancements: workflow tasks, risk assessments and overrides, duplicate links

Revision ID: f1a2b3c4d5e6
Revises: e8b5c2d91f47

NOT APPLIED to any database by this file. Run only against an isolated test database,
and only after approval for the application database (see
docs/enterprise_blueprint/11_Implementation_Plan.md).

Additive only: creates four new tables and changes no existing table or row.
Append-only tables refuse UPDATE and DELETE through a trigger (same approach as
the findings lifecycle in e8b5c2d91f47).
Downgrade drops only the tables created here.
"""
import sqlalchemy as sa
from alembic import op

revision = "f1a2b3c4d5e6"
down_revision = "e8b5c2d91f47"
branch_labels = None
depends_on = None

TASK_STATUS = "'OPEN','IN_PROGRESS','DONE','ESCALATED','CANCELLED'"

_BLOCK_CHANGE_FN = """
CREATE OR REPLACE FUNCTION heron_block_change() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION '% on % is not permitted: this table is append-only', TG_OP, TG_TABLE_NAME
    USING ERRCODE = 'insufficient_privilege';
END;
$$ LANGUAGE plpgsql;
"""


def _append_only(table: str) -> None:
    op.execute(
        f"CREATE TRIGGER trg_{table}_append_only BEFORE UPDATE OR DELETE ON {table} "
        f"FOR EACH ROW EXECUTE FUNCTION heron_block_change();"
    )


def upgrade() -> None:
    op.execute(_BLOCK_CHANGE_FN)

    op.create_table(
        "workflow_tasks",
        sa.Column("task_id", sa.String(36), primary_key=True),
        sa.Column("audit_case_id", sa.Text, sa.ForeignKey("audit_cases.case_id"), nullable=False),
        sa.Column("stage", sa.String(40), nullable=False),
        sa.Column("owner_id", sa.String(120), nullable=False),
        sa.Column("status", sa.String(30), nullable=False, server_default="OPEN"),
        sa.Column("due_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(f"status IN ({TASK_STATUS})", name="ck_workflow_task_status"),
        sa.CheckConstraint("btrim(owner_id) <> ''", name="ck_workflow_task_owner"),
    )
    op.create_index("ix_workflow_tasks_case", "workflow_tasks", ["audit_case_id"])
    op.create_index("ix_workflow_tasks_owner_status", "workflow_tasks", ["owner_id", "status"])

    op.create_table(
        "workflow_transitions",
        sa.Column("transition_id", sa.String(36), primary_key=True),
        sa.Column("task_id", sa.String(36), sa.ForeignKey("workflow_tasks.task_id"), nullable=False),
        sa.Column("from_state", sa.String(30), nullable=False),
        sa.Column("to_state", sa.String(30), nullable=False),
        sa.Column("actor_id", sa.String(120), nullable=False),
        sa.Column("reason", sa.Text, nullable=False, server_default=""),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "to_state NOT IN ('RETURNED','REJECTED','REASSIGNED','ESCALATED') OR btrim(reason) <> ''",
            name="ck_workflow_transition_reason",
        ),
        sa.CheckConstraint("btrim(actor_id) <> ''", name="ck_workflow_transition_actor"),
    )
    op.create_index("ix_workflow_transitions_task", "workflow_transitions", ["task_id"])
    _append_only("workflow_transitions")

    op.create_table(
        "risk_assessments",
        sa.Column("assessment_id", sa.String(36), primary_key=True),
        sa.Column("audit_case_id", sa.Text, sa.ForeignKey("audit_cases.case_id"), nullable=False),
        sa.Column("indicator_code", sa.String(40), nullable=False),
        sa.Column("indicator_version", sa.String(20), nullable=False),
        sa.Column("severity", sa.String(20), nullable=False),
        sa.Column("configured", sa.Boolean, nullable=False),
        sa.Column("triggered", sa.Boolean, nullable=False),
        sa.Column("explanation", sa.Text, nullable=False),
        sa.Column("inputs_json", sa.Text, nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("NOT (triggered AND NOT configured)", name="ck_risk_triggered_needs_config"),
    )
    op.create_index("ix_risk_assessments_case", "risk_assessments", ["audit_case_id"])
    _append_only("risk_assessments")

    op.create_table(
        "risk_overrides",
        sa.Column("override_id", sa.String(36), primary_key=True),
        sa.Column("assessment_id", sa.String(36), sa.ForeignKey("risk_assessments.assessment_id"), nullable=False),
        sa.Column("actor_id", sa.String(120), nullable=False),
        sa.Column("reason", sa.Text, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("btrim(reason) <> ''", name="ck_risk_override_reason"),
        sa.CheckConstraint("btrim(actor_id) <> ''", name="ck_risk_override_actor"),
    )
    _append_only("risk_overrides")

    op.create_table(
        "document_duplicate_links",
        sa.Column("link_id", sa.String(36), primary_key=True),
        sa.Column("document_id", sa.String(80), nullable=False),
        sa.Column("duplicate_of_document_id", sa.String(80), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("document_id <> duplicate_of_document_id", name="ck_duplicate_not_self"),
        sa.CheckConstraint("length(sha256) = 64", name="ck_duplicate_sha256_len"),
        sa.UniqueConstraint("document_id", "duplicate_of_document_id", name="uq_duplicate_pair"),
    )


def downgrade() -> None:
    # Refuse if any new table holds rows: once used, these hold audit evidence.
    conn = op.get_bind()
    for table in ("workflow_tasks", "workflow_transitions", "risk_assessments",
                  "risk_overrides", "document_duplicate_links"):
        count = conn.execute(sa.text(f"SELECT count(*) FROM {table}")).scalar()
        if count:
            raise RuntimeError(
                f"Downgrade refused: {table} holds {count} row(s). These tables are audit evidence."
            )
    op.drop_table("document_duplicate_links")
    op.drop_table("risk_overrides")
    op.drop_table("risk_assessments")
    op.drop_table("workflow_transitions")
    op.drop_table("workflow_tasks")
    op.execute("DROP FUNCTION IF EXISTS heron_block_change();")
