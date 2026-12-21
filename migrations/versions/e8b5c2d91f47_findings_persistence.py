"""structured findings persistence (case-first, immutable content, guarded lifecycle)

Revision ID: e8b5c2d91f47
Revises: d7a2f4c18e55

DRAFT - not applied to any existing database. Design: ops/FINDINGS_DESIGN.md.

* audit_findings gains the 13 mandatory finding fields, a mandatory audit_case_id
  (primary relationship) and an OPTIONAL loan_record_id.
* finding_evidence is a new append-only table (snapshots of extracted and calculated
  values, including the unrounded figure and rounding information).
* Database triggers enforce what the service also enforces: immutable content, one
  lifecycle dimension per update, allowed transitions only, a matching audit event
  for every change (deferred), locked-case insert block, same-case loan link,
  same-case supersession, append-only evidence.
* Additive. Refuses to run if audit_findings already holds rows (none today).
  Downgrade refuses if any finding or evidence row exists: findings are audit evidence.
"""
import sqlalchemy as sa
from alembic import op

revision = "e8b5c2d91f47"
down_revision = "d7a2f4c18e55"
branch_labels = None
depends_on = None

SEVERITIES = "'CRITICAL','HIGH','MEDIUM','LOW','INFORMATIONAL'"
REVIEW = "'PENDING_HUMAN_REVIEW','ACCEPTED','REJECTED','NEEDS_MORE_EVIDENCE'"
WORKFLOW = "'OPEN','RESPONDED','RETURNED','CLOSED'"

CHECKS = [
    ("ck_finding_severity", f"severity IN ({SEVERITIES})"),
    ("ck_finding_confidence", "confidence >= 0 AND confidence <= 1"),
    ("ck_finding_page", "source_page >= 1"),
    ("ck_finding_review_status", f"review_status IN ({REVIEW})"),
    ("ck_finding_status", f"status IN ({WORKFLOW})"),
    ("ck_finding_closure_status", "closure_status IN ('OPEN','CLOSED')"),
    ("ck_finding_creator_type", "created_by_type IN ('HUMAN','SOFTWARE')"),
    ("ck_finding_closure_matches_status", "(closure_status = 'CLOSED') = (status = 'CLOSED')"),
    ("ck_finding_workflow_needs_accepted", "status = 'OPEN' OR review_status = 'ACCEPTED'"),
    ("ck_finding_reviewer_independent",
     "reviewer_id IS NULL OR (reviewer_id <> created_by_id AND review_status <> 'PENDING_HUMAN_REVIEW')"),
    ("ck_finding_review_recorded",
     "review_status = 'PENDING_HUMAN_REVIEW' OR (reviewer_id IS NOT NULL AND btrim(coalesce(review_comment, '')) <> '')"),
    ("ck_finding_closer_independent",
     "closure_status = 'OPEN' OR (closed_by_id IS NOT NULL AND btrim(coalesce(closure_comment, '')) <> '' "
     "AND closed_by_id <> created_by_id AND closed_by_id IS DISTINCT FROM last_responder_id)"),
    ("ck_finding_loan_link", "loan_record_id IS NULL OR (loan_record_id = loan_id AND branch_id IS NOT NULL)"),
    ("ck_finding_impact_paise", "financial_impact IS NULL OR financial_impact = round(financial_impact, 2)"),
    ("ck_finding_supersede",
     "supersedes_finding_id IS NULL OR (supersedes_finding_id <> finding_id "
     "AND btrim(coalesce(supersede_reason, '')) <> '')"),
]

CONTENT_COLUMNS = (
    "finding_id, audit_case_id, loan_id, branch_id, loan_record_id, loan_reference, rule_id, outcome, "
    "severity, observation, requires_human_signoff, source_document_id, source_document_name, "
    "source_page, evidence, confidence, limitations, corrective_action, financial_impact, "
    "created_by_id, created_by_type, content_sha256, supersedes_finding_id, supersede_reason, created_at"
)
OLD_CONTENT = ", ".join("OLD." + c.strip() for c in CONTENT_COLUMNS.split(","))
NEW_CONTENT = ", ".join("NEW." + c.strip() for c in CONTENT_COLUMNS.split(","))

GUARD_INSERT = f"""
CREATE OR REPLACE FUNCTION findings_guard_insert() RETURNS TRIGGER AS $$
DECLARE c RECORD; sup RECORD; cursor_id TEXT; hops INTEGER := 0;
BEGIN
    -- FOR SHARE: a concurrent status change of the case waits for this insert (or the
    -- insert waits for it), so a finding can never slip into a case that is being locked.
    SELECT status, loan_reference INTO c FROM audit_cases WHERE case_id = NEW.audit_case_id FOR SHARE;
    IF NOT FOUND THEN RAISE EXCEPTION 'Audit case not found'; END IF;
    IF c.status IN ('Approved', 'Under Review', 'Submitted for Checker') THEN
        RAISE EXCEPTION 'Case is locked';
    END IF;
    IF NEW.loan_record_id IS NOT NULL
       AND lower(btrim(coalesce(c.loan_reference, ''))) <> lower(btrim(NEW.loan_record_id)) THEN
        RAISE EXCEPTION 'Loan record does not belong to this audit case';
    END IF;
    IF NEW.review_status <> 'PENDING_HUMAN_REVIEW' OR NEW.status <> 'OPEN' OR NEW.closure_status <> 'OPEN'
       OR NEW.lifecycle_version <> 0 OR NEW.reviewer_id IS NOT NULL
       OR NEW.last_responder_id IS NOT NULL OR NEW.closed_by_id IS NOT NULL THEN
        RAISE EXCEPTION 'Finding must start unreviewed and open';
    END IF;
    IF NEW.supersedes_finding_id IS NOT NULL THEN
        SELECT audit_case_id, review_status, supersedes_finding_id AS parent INTO sup
          FROM audit_findings WHERE finding_id = NEW.supersedes_finding_id;
        IF NOT FOUND THEN RAISE EXCEPTION 'Superseded finding not found'; END IF;
        IF sup.audit_case_id <> NEW.audit_case_id THEN
            RAISE EXCEPTION 'Superseding finding must belong to the same audit case';
        END IF;
        IF sup.review_status NOT IN ('ACCEPTED', 'REJECTED') THEN
            RAISE EXCEPTION 'Only a reviewed (accepted or rejected) finding can be superseded';
        END IF;
        -- defence in depth: the chain above must never lead back to this finding
        cursor_id := NEW.supersedes_finding_id;
        WHILE cursor_id IS NOT NULL AND hops < 1000 LOOP
            IF cursor_id = NEW.finding_id THEN RAISE EXCEPTION 'Circular supersession chain'; END IF;
            SELECT supersedes_finding_id INTO cursor_id FROM audit_findings WHERE finding_id = cursor_id;
            hops := hops + 1;
        END LOOP;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql
"""

GUARD_UPDATE = f"""
CREATE OR REPLACE FUNCTION findings_guard_update() RETURNS TRIGGER AS $$
DECLARE review_changed BOOLEAN; workflow_changed BOOLEAN;
BEGIN
    IF ROW({OLD_CONTENT}) IS DISTINCT FROM ROW({NEW_CONTENT}) THEN
        RAISE EXCEPTION 'Finding content cannot be changed';
    END IF;
    IF NEW.lifecycle_version <> OLD.lifecycle_version + 1 THEN
        RAISE EXCEPTION 'Stale or skipped lifecycle version';
    END IF;
    review_changed := ROW(NEW.review_status, NEW.reviewer_id, NEW.review_comment, NEW.reviewed_at)
        IS DISTINCT FROM ROW(OLD.review_status, OLD.reviewer_id, OLD.review_comment, OLD.reviewed_at);
    workflow_changed := ROW(NEW.status, NEW.closure_status, NEW.last_responder_id, NEW.closed_by_id,
                            NEW.closed_at, NEW.closure_comment)
        IS DISTINCT FROM ROW(OLD.status, OLD.closure_status, OLD.last_responder_id, OLD.closed_by_id,
                             OLD.closed_at, OLD.closure_comment);
    IF review_changed AND workflow_changed THEN
        RAISE EXCEPTION 'Only one lifecycle dimension may change per update';
    END IF;
    IF NOT review_changed AND NOT workflow_changed THEN
        RAISE EXCEPTION 'No lifecycle change';
    END IF;
    IF review_changed THEN
        IF NEW.review_status = OLD.review_status THEN
            RAISE EXCEPTION 'Review details cannot change without a review transition';
        END IF;
        IF OLD.closure_status = 'CLOSED' THEN
            RAISE EXCEPTION 'A closed finding cannot be reviewed';
        END IF;
        IF (OLD.review_status, NEW.review_status) NOT IN (
            ('PENDING_HUMAN_REVIEW', 'ACCEPTED'), ('PENDING_HUMAN_REVIEW', 'REJECTED'),
            ('PENDING_HUMAN_REVIEW', 'NEEDS_MORE_EVIDENCE'), ('NEEDS_MORE_EVIDENCE', 'PENDING_HUMAN_REVIEW'),
            ('NEEDS_MORE_EVIDENCE', 'ACCEPTED'), ('NEEDS_MORE_EVIDENCE', 'REJECTED')) THEN
            RAISE EXCEPTION 'Invalid review transition % -> %', OLD.review_status, NEW.review_status;
        END IF;
    ELSE
        IF NEW.status = OLD.status AND NEW.closure_status = OLD.closure_status THEN
            RAISE EXCEPTION 'Workflow details cannot change without a status transition';
        END IF;
        IF OLD.review_status <> 'ACCEPTED' THEN
            RAISE EXCEPTION 'Only an accepted finding can move through the response workflow';
        END IF;
        IF (OLD.status, NEW.status) NOT IN (
            ('OPEN', 'RESPONDED'), ('RETURNED', 'RESPONDED'), ('RESPONDED', 'RETURNED'),
            ('RESPONDED', 'CLOSED'), ('CLOSED', 'OPEN')) THEN
            RAISE EXCEPTION 'Invalid workflow transition % -> %', OLD.status, NEW.status;
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql
"""

REQUIRE_EVENT = """
CREATE OR REPLACE FUNCTION findings_require_event() RETURNS TRIGGER AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM audit_events
         WHERE resource_type = 'FINDING' AND resource_id = NEW.finding_id
           AND details->>'lifecycle_version' = NEW.lifecycle_version::text) THEN
        RAISE EXCEPTION 'Finding change has no audit event (finding %, version %)',
            NEW.finding_id, NEW.lifecycle_version;
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql
"""

EVIDENCE_GUARD = """
CREATE OR REPLACE FUNCTION finding_evidence_guard_insert() RETURNS TRIGGER AS $$
DECLARE f RECORD;
BEGIN
    SELECT review_status, closure_status INTO f FROM audit_findings WHERE finding_id = NEW.finding_id FOR SHARE;
    IF NOT FOUND THEN RAISE EXCEPTION 'Finding not found'; END IF;
    IF f.closure_status = 'CLOSED' OR f.review_status NOT IN ('PENDING_HUMAN_REVIEW', 'NEEDS_MORE_EVIDENCE') THEN
        RAISE EXCEPTION 'Evidence can only be added while a finding awaits review or more evidence';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql
"""

CASE_LOAN_GUARD = """
CREATE OR REPLACE FUNCTION audit_cases_guard_loan_reference() RETURNS TRIGGER AS $$
BEGIN
    IF NEW.loan_reference IS DISTINCT FROM OLD.loan_reference AND EXISTS (
        SELECT 1 FROM audit_findings WHERE audit_case_id = OLD.case_id AND loan_record_id IS NOT NULL) THEN
        RAISE EXCEPTION 'Loan reference cannot change while findings are linked to a loan record';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql
"""

GRANTS = """
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'heron_app') THEN
        REVOKE UPDATE, DELETE, TRUNCATE ON audit_findings FROM heron_app;
        GRANT SELECT, INSERT ON audit_findings TO heron_app;
        GRANT UPDATE (review_status, reviewer_id, review_comment, reviewed_at, status, closure_status,
                      last_responder_id, closed_by_id, closed_at, closure_comment, lifecycle_version)
            ON audit_findings TO heron_app;
        REVOKE UPDATE, DELETE, TRUNCATE ON finding_evidence FROM heron_app;
        GRANT SELECT, INSERT ON finding_evidence TO heron_app;
    END IF;
END $$
"""


def _bind():
    return op.get_bind()


def upgrade():
    if not op.get_context().as_sql:
        bind = _bind()
        if not bind.execute(sa.text("SELECT to_regclass('public.audit_cases')")).scalar():
            raise RuntimeError("audit_cases is missing: run revision c3d41a7e9b10 first")
        n = bind.execute(sa.text("SELECT count(*) FROM audit_findings")).scalar()
        if n:
            raise RuntimeError(
                f"audit_findings already holds {n} row(s); a reviewed backfill is required "
                "before this migration (each row needs an audit case). Nothing was changed."
            )

    op.create_unique_constraint("uq_loan_branch", "loan_records", ["loan_id", "branch_id"])
    op.alter_column("audit_findings", "loan_id", existing_type=sa.String(80), nullable=True)
    op.alter_column("audit_findings", "branch_id", existing_type=sa.String(64), nullable=True)

    def col(name, type_, **kw):
        op.add_column("audit_findings", sa.Column(name, type_, **kw))

    col("audit_case_id", sa.Text(), nullable=False)
    col("loan_record_id", sa.String(80))
    col("loan_reference", sa.String(80), nullable=False)
    col("source_document_id", sa.String(36))
    col("source_document_name", sa.String(255), nullable=False)
    col("source_page", sa.Integer(), nullable=False)
    col("evidence", sa.Text(), nullable=False)
    col("confidence", sa.Numeric(4, 3), nullable=False)
    col("limitations", sa.Text(), nullable=False)
    col("corrective_action", sa.Text(), nullable=False)
    col("financial_impact", sa.Numeric(18, 2))
    col("created_by_id", sa.String(120), nullable=False)
    col("created_by_type", sa.String(10), nullable=False)
    col("content_sha256", sa.String(64), nullable=False)
    col("supersedes_finding_id", sa.String(36))
    col("supersede_reason", sa.Text())
    col("review_status", sa.String(30), nullable=False, server_default="PENDING_HUMAN_REVIEW")
    col("reviewer_id", sa.String(120))
    col("review_comment", sa.Text())
    col("reviewed_at", sa.DateTime(timezone=True))
    col("closure_status", sa.String(10), nullable=False, server_default="OPEN")
    col("last_responder_id", sa.String(120))
    col("closed_by_id", sa.String(120))
    col("closed_at", sa.DateTime(timezone=True))
    col("closure_comment", sa.Text())
    col("lifecycle_version", sa.Integer(), nullable=False, server_default="0")

    op.create_foreign_key("fk_finding_case", "audit_findings", "audit_cases", ["audit_case_id"], ["case_id"], ondelete="RESTRICT")
    op.create_foreign_key("fk_finding_document", "audit_findings", "loan_documents", ["source_document_id"], ["document_id"], ondelete="RESTRICT")
    op.create_foreign_key("fk_finding_supersedes", "audit_findings", "audit_findings", ["supersedes_finding_id"], ["finding_id"], ondelete="RESTRICT")
    op.create_foreign_key("fk_finding_loan_branch", "audit_findings", "loan_records", ["loan_record_id", "branch_id"], ["loan_id", "branch_id"], ondelete="RESTRICT")
    for name, expr in CHECKS:
        op.create_check_constraint(name, "audit_findings", expr)
    op.create_index("ix_audit_findings_audit_case_id", "audit_findings", ["audit_case_id"])
    op.create_index("ix_audit_findings_case_review", "audit_findings", ["audit_case_id", "review_status"])
    op.create_index("ix_audit_findings_status", "audit_findings", ["status"])
    op.create_index("uq_audit_findings_supersedes", "audit_findings", ["supersedes_finding_id"], unique=True,
                    postgresql_where=sa.text("supersedes_finding_id IS NOT NULL"))
    op.create_index("ix_audit_events_resource", "audit_events", ["resource_type", "resource_id", "created_at"])

    op.create_table(
        "finding_evidence",
        sa.Column("evidence_id", sa.String(36), primary_key=True),
        sa.Column("finding_id", sa.String(36), sa.ForeignKey("audit_findings.finding_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("document_id", sa.String(36), sa.ForeignKey("loan_documents.document_id", ondelete="RESTRICT")),
        sa.Column("document_sha256", sa.String(64)),
        sa.Column("page", sa.Integer()),
        sa.Column("field_name", sa.String(120)),
        sa.Column("extracted_value", sa.Text()),
        sa.Column("excerpt", sa.Text()),
        sa.Column("extraction_method", sa.String(120)),
        sa.Column("extraction_confidence", sa.Numeric(4, 3)),
        sa.Column("calculation_method", sa.String(200)),
        sa.Column("unrounded_extracted", sa.Numeric()),
        sa.Column("unrounded_calculated", sa.Numeric()),
        sa.Column("unrounded_difference", sa.Numeric()),
        sa.Column("rounding_mode", sa.String(20)),
        sa.Column("rounding_scale", sa.Integer()),
        sa.Column("tolerance", sa.Numeric()),
        sa.Column("row_sha256", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(120), nullable=False),
        sa.CheckConstraint("kind IN ('EXTRACTION','CALCULATION')", name="ck_evidence_kind"),
        sa.CheckConstraint("page IS NULL OR page >= 1", name="ck_evidence_page"),
    )
    op.create_index("ix_finding_evidence_finding_id", "finding_evidence", ["finding_id"])
    op.create_index("ix_finding_evidence_doc", "finding_evidence", ["document_id", "document_sha256"])

    for ddl in (GUARD_INSERT, GUARD_UPDATE, REQUIRE_EVENT, EVIDENCE_GUARD, CASE_LOAN_GUARD):
        op.execute(ddl)
    op.execute("CREATE TRIGGER findings_guard_insert_trg BEFORE INSERT ON audit_findings "
               "FOR EACH ROW EXECUTE FUNCTION findings_guard_insert()")
    op.execute("CREATE TRIGGER findings_guard_update_trg BEFORE UPDATE ON audit_findings "
               "FOR EACH ROW EXECUTE FUNCTION findings_guard_update()")
    op.execute("CREATE TRIGGER findings_no_delete_trg BEFORE DELETE ON audit_findings "
               "FOR EACH ROW EXECUTE FUNCTION prevent_history_mutation()")
    # Row triggers do not fire for TRUNCATE; block it for the table owner as well.
    op.execute("CREATE TRIGGER findings_no_truncate_trg BEFORE TRUNCATE ON audit_findings "
               "FOR EACH STATEMENT EXECUTE FUNCTION prevent_history_mutation()")
    op.execute("CREATE TRIGGER finding_evidence_no_truncate_trg BEFORE TRUNCATE ON finding_evidence "
               "FOR EACH STATEMENT EXECUTE FUNCTION prevent_history_mutation()")
    op.execute("CREATE CONSTRAINT TRIGGER findings_require_event_trg AFTER INSERT OR UPDATE ON audit_findings "
               "DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION findings_require_event()")
    op.execute("CREATE TRIGGER finding_evidence_guard_trg BEFORE INSERT ON finding_evidence "
               "FOR EACH ROW EXECUTE FUNCTION finding_evidence_guard_insert()")
    for verb in ("UPDATE", "DELETE"):
        op.execute(f"CREATE TRIGGER finding_evidence_no_{verb.lower()}_trg BEFORE {verb} ON finding_evidence "
                   "FOR EACH ROW EXECUTE FUNCTION prevent_history_mutation()")
    op.execute("CREATE TRIGGER audit_cases_loan_reference_guard BEFORE UPDATE OF loan_reference ON audit_cases "
               "FOR EACH ROW EXECUTE FUNCTION audit_cases_guard_loan_reference()")
    op.execute(GRANTS)


def downgrade():
    if not op.get_context().as_sql:
        bind = _bind()
        n = bind.execute(sa.text("SELECT (SELECT count(*) FROM audit_findings) + (SELECT count(*) FROM finding_evidence)")).scalar()
        if n:
            raise RuntimeError(
                "Findings and their evidence are audit records; downgrade refused. "
                "Restore from backup instead."
            )
    op.execute("DROP TRIGGER IF EXISTS audit_cases_loan_reference_guard ON audit_cases")
    op.execute("DROP TABLE finding_evidence")
    op.execute("DROP TRIGGER IF EXISTS findings_require_event_trg ON audit_findings")
    for trg in ("findings_guard_insert_trg", "findings_guard_update_trg", "findings_no_delete_trg", "findings_no_truncate_trg"):
        op.execute(f"DROP TRIGGER IF EXISTS {trg} ON audit_findings")
    for fn in ("findings_guard_insert", "findings_guard_update", "findings_require_event",
               "finding_evidence_guard_insert", "audit_cases_guard_loan_reference"):
        op.execute(f"DROP FUNCTION IF EXISTS {fn}()")
    op.drop_index("ix_audit_events_resource", table_name="audit_events")
    op.drop_index("uq_audit_findings_supersedes", table_name="audit_findings")
    op.drop_index("ix_audit_findings_status", table_name="audit_findings")
    op.drop_index("ix_audit_findings_case_review", table_name="audit_findings")
    op.drop_index("ix_audit_findings_audit_case_id", table_name="audit_findings")
    for name, _ in reversed(CHECKS):
        op.drop_constraint(name, "audit_findings", type_="check")
    for fk in ("fk_finding_loan_branch", "fk_finding_supersedes", "fk_finding_document", "fk_finding_case"):
        op.drop_constraint(fk, "audit_findings", type_="foreignkey")
    for c in ("lifecycle_version", "closure_comment", "closed_at", "closed_by_id", "last_responder_id",
              "closure_status", "reviewed_at", "review_comment", "reviewer_id", "review_status",
              "supersede_reason", "supersedes_finding_id", "content_sha256", "created_by_type",
              "created_by_id", "financial_impact", "corrective_action", "limitations", "confidence",
              "evidence", "source_page", "source_document_name", "source_document_id",
              "loan_reference", "loan_record_id", "audit_case_id"):
        op.drop_column("audit_findings", c)
    op.alter_column("audit_findings", "branch_id", existing_type=sa.String(64), nullable=False)
    op.alter_column("audit_findings", "loan_id", existing_type=sa.String(80), nullable=False)
    op.drop_constraint("uq_loan_branch", "loan_records", type_="unique")
