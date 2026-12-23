"""workflow escalations: escalation level on tasks and an append-only escalation history

Revision ID: a7c3e91d2b44
Revises: f1a2b3c4d5e6

NOT APPLIED. Review the generated SQL first (alembic upgrade f1a2b3c4d5e6:a7c3e91d2b44 --sql).
Additive: one column with a default on workflow_tasks, and one new append-only table.
Downgrade refuses while escalation rows exist.
"""
import sqlalchemy as sa
from alembic import op

revision = "a7c3e91d2b44"
down_revision = "f1a2b3c4d5e6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("workflow_tasks", sa.Column("escalation_level", sa.Integer, nullable=False,
                                              server_default="0"))
    op.add_column("workflow_tasks", sa.Column("assigned_by", sa.String(120), nullable=True))
    op.create_check_constraint("ck_workflow_task_escalation_level", "workflow_tasks",
                               "escalation_level >= 0")
    op.create_table(
        "workflow_escalations",
        sa.Column("escalation_id", sa.String(36), primary_key=True),
        sa.Column("task_id", sa.String(36), sa.ForeignKey("workflow_tasks.task_id"), nullable=False),
        sa.Column("from_level", sa.Integer, nullable=False),
        sa.Column("to_level", sa.Integer, nullable=False),
        sa.Column("escalated_to", sa.String(120), nullable=False),
        sa.Column("reason", sa.Text, nullable=False),
        sa.Column("actor_id", sa.String(120), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("to_level = from_level + 1", name="ck_escalation_one_step"),
        sa.CheckConstraint("btrim(reason) <> ''", name="ck_escalation_reason"),
    )
    op.create_index("ix_workflow_escalations_task", "workflow_escalations", ["task_id"])
    op.execute(
        "CREATE TRIGGER trg_workflow_escalations_append_only BEFORE UPDATE OR DELETE "
        "ON workflow_escalations FOR EACH ROW EXECUTE FUNCTION heron_block_change();"
    )


def downgrade() -> None:
    conn = op.get_bind()
    if conn.execute(sa.text("SELECT count(*) FROM workflow_escalations")).scalar():
        raise RuntimeError("Downgrade refused: workflow_escalations holds audit evidence.")
    op.drop_table("workflow_escalations")
    op.drop_constraint("ck_workflow_task_escalation_level", "workflow_tasks", type_="check")
    op.drop_column("workflow_tasks", "assigned_by")
    op.drop_column("workflow_tasks", "escalation_level")
