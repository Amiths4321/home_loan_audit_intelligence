"""SQLAlchemy persistence models for HeronIDP.

These models store synthetic/de-identified audit data. Production migrations,
bank-approved retention, encryption, and database-level access controls remain
deployment responsibilities.
"""
from datetime import datetime, timezone
from sqlalchemy import (
    Boolean, CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, Index, Integer,
    Numeric, String, Text, UniqueConstraint, func, text
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import JSON
from src.db.base import Base

def utcnow():
    return datetime.now(timezone.utc)

class Branch(Base):
    __tablename__ = "branches"
    branch_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    branch_name: Mapped[str] = mapped_column(String(200), nullable=False)
    state: Mapped[str] = mapped_column(String(100), nullable=False)
    region_id: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    zone_id: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    city: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    branch_type: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    active_status: Mapped[str] = mapped_column(String(30), nullable=False, default="ACTIVE")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    loans: Mapped[list["LoanRecord"]] = relationship(back_populates="branch")

class LoanRecord(Base):
    __tablename__ = "loan_records"
    loan_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    branch_id: Mapped[str] = mapped_column(ForeignKey("branches.branch_id", ondelete="RESTRICT"), nullable=False, index=True)
    loan_status: Mapped[str] = mapped_column(String(40), nullable=False, default="UNKNOWN")
    sanctioned_amount: Mapped[float | None] = mapped_column(Numeric(18, 2))
    disbursed_amount: Mapped[float | None] = mapped_column(Numeric(18, 2))
    dpd: Mapped[int | None] = mapped_column(Integer)
    source_payload: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)
    branch: Mapped[Branch] = relationship(back_populates="loans")
    documents: Mapped[list["LoanDocument"]] = relationship(back_populates="loan")
    findings: Mapped[list["AuditFinding"]] = relationship(
        back_populates="loan", foreign_keys="AuditFinding.loan_id"
    )
    __table_args__ = (
        CheckConstraint("dpd IS NULL OR dpd >= 0", name="ck_loan_dpd_nonnegative"),
        Index("ix_loan_status_branch", "loan_status", "branch_id"),
        # Target of audit_findings' composite (loan_record_id, branch_id) foreign key.
        UniqueConstraint("loan_id", "branch_id", name="uq_loan_branch"),
    )

class LoanDocument(Base):
    __tablename__ = "loan_documents"
    document_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    loan_id: Mapped[str] = mapped_column(ForeignKey("loan_records.loan_id", ondelete="RESTRICT"), nullable=False, index=True)
    branch_id: Mapped[str] = mapped_column(ForeignKey("branches.branch_id", ondelete="RESTRICT"), nullable=False, index=True)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    content_type: Mapped[str] = mapped_column(String(120), nullable=False, default="application/octet-stream")
    storage_key: Mapped[str] = mapped_column(String(500), nullable=False)
    ingestion_status: Mapped[str] = mapped_column(String(40), nullable=False, default="INGESTED")
    uploaded_by: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    loan: Mapped[LoanRecord] = relationship(back_populates="documents")
    __table_args__ = (UniqueConstraint("loan_id", "sha256", name="uq_loan_document_hash"),)

class AuditCase(Base):
    """Mirror of the audit_cases table created by heron_pg (revision c3d41a7e9b10).

    The table is owned by raw SQL (heron_pg.create_base_tables) and is excluded from
    Alembic's drift comparison (migrations/env.py RAW_SQL_TABLES). The mapping exists
    so that audit_findings can declare its foreign key and so tests that build the
    schema with create_all() get the same table. Keep column types identical to the
    raw DDL (TEXT everywhere, including timestamps).
    """
    __tablename__ = "audit_cases"
    case_id: Mapped[str] = mapped_column(Text, primary_key=True)
    case_name: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str | None] = mapped_column(Text)
    maker: Mapped[str | None] = mapped_column(Text)
    checker: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[str | None] = mapped_column(Text)
    decision_note: Mapped[str | None] = mapped_column(Text)
    documents_json: Mapped[str | None] = mapped_column(Text, server_default=text("'[]'"))
    snapshot_json: Mapped[str | None] = mapped_column(Text, server_default=text("'{}'"))
    critical_count: Mapped[int | None] = mapped_column(Integer, server_default=text("0"))
    major_count: Mapped[int | None] = mapped_column(Integer, server_default=text("0"))
    review_count: Mapped[int | None] = mapped_column(Integer, server_default=text("0"))
    ocr_failure_count: Mapped[int | None] = mapped_column(Integer, server_default=text("0"))
    loan_reference: Mapped[str | None] = mapped_column(Text, server_default=text("''"))
    borrower_masked: Mapped[str | None] = mapped_column(Text, server_default=text("''"))
    assigned_to: Mapped[str | None] = mapped_column(Text, server_default=text("''"))
    due_date: Mapped[str | None] = mapped_column(Text, server_default=text("''"))


SEVERITY_VALUES = ("CRITICAL", "HIGH", "MEDIUM", "LOW", "INFORMATIONAL")
REVIEW_STATUS_VALUES = ("PENDING_HUMAN_REVIEW", "ACCEPTED", "REJECTED", "NEEDS_MORE_EVIDENCE")
WORKFLOW_STATUS_VALUES = ("OPEN", "RESPONDED", "RETURNED", "CLOSED")


def _in(column: str, values) -> str:
    return f"{column} IN (" + ", ".join(f"'{v}'" for v in values) + ")"


class AuditFinding(Base):
    """A structured audit finding.

    Content columns are immutable (database trigger). Only the review and workflow
    lifecycle columns change, one dimension per update, with lifecycle_version
    incremented and a matching audit_events row (deferred constraint trigger).
    See migrations/versions/e8b5c2d91f47_findings_persistence.py.
    """
    __tablename__ = "audit_findings"
    finding_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    # --- case / loan relationship ------------------------------------------------
    audit_case_id: Mapped[str] = mapped_column(
        ForeignKey("audit_cases.case_id", ondelete="RESTRICT"), nullable=False, index=True
    )
    loan_id: Mapped[str | None] = mapped_column(
        ForeignKey("loan_records.loan_id", ondelete="RESTRICT"), index=True
    )
    branch_id: Mapped[str | None] = mapped_column(
        ForeignKey("branches.branch_id", ondelete="RESTRICT"), index=True
    )
    loan_record_id: Mapped[str | None] = mapped_column(String(80))
    loan_reference: Mapped[str] = mapped_column(String(80), nullable=False)
    # --- immutable content -------------------------------------------------------
    rule_id: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    outcome: Mapped[str] = mapped_column(String(30), nullable=False)
    severity: Mapped[str] = mapped_column(String(30), nullable=False, default="MEDIUM")
    observation: Mapped[str] = mapped_column(Text, nullable=False, default="")
    requires_human_signoff: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    source_document_id: Mapped[str | None] = mapped_column(
        ForeignKey("loan_documents.document_id", ondelete="RESTRICT")
    )
    source_document_name: Mapped[str] = mapped_column(String(255), nullable=False)
    source_page: Mapped[int] = mapped_column(Integer, nullable=False)
    evidence: Mapped[str] = mapped_column(Text, nullable=False)
    confidence: Mapped[float] = mapped_column(Numeric(4, 3), nullable=False)
    limitations: Mapped[str] = mapped_column(Text, nullable=False)
    corrective_action: Mapped[str] = mapped_column(Text, nullable=False)
    financial_impact: Mapped[float | None] = mapped_column(Numeric(18, 2))
    created_by_id: Mapped[str] = mapped_column(String(120), nullable=False)
    created_by_type: Mapped[str] = mapped_column(String(10), nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    supersedes_finding_id: Mapped[str | None] = mapped_column(
        ForeignKey("audit_findings.finding_id", ondelete="RESTRICT")
    )
    supersede_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    # --- review dimension (human triage) ------------------------------------------
    review_status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="PENDING_HUMAN_REVIEW", server_default="PENDING_HUMAN_REVIEW"
    )
    reviewer_id: Mapped[str | None] = mapped_column(String(120))
    review_comment: Mapped[str | None] = mapped_column(Text)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # --- workflow dimension (branch response / checker closure) -------------------
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="OPEN")
    closure_status: Mapped[str] = mapped_column(
        String(10), nullable=False, default="OPEN", server_default="OPEN"
    )
    last_responder_id: Mapped[str | None] = mapped_column(String(120))
    closed_by_id: Mapped[str | None] = mapped_column(String(120))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closure_comment: Mapped[str | None] = mapped_column(Text)
    lifecycle_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    loan: Mapped["LoanRecord | None"] = relationship(back_populates="findings", foreign_keys=[loan_id])
    evidence_items: Mapped[list["FindingEvidence"]] = relationship(back_populates="finding")
    __table_args__ = (
        ForeignKeyConstraint(
            ["loan_record_id", "branch_id"], ["loan_records.loan_id", "loan_records.branch_id"],
            name="fk_finding_loan_branch", ondelete="RESTRICT",
        ),
        CheckConstraint(_in("severity", SEVERITY_VALUES), name="ck_finding_severity"),
        CheckConstraint("confidence >= 0 AND confidence <= 1", name="ck_finding_confidence"),
        CheckConstraint("source_page >= 1", name="ck_finding_page"),
        CheckConstraint(_in("review_status", REVIEW_STATUS_VALUES), name="ck_finding_review_status"),
        CheckConstraint(_in("status", WORKFLOW_STATUS_VALUES), name="ck_finding_status"),
        CheckConstraint(_in("closure_status", ("OPEN", "CLOSED")), name="ck_finding_closure_status"),
        CheckConstraint(_in("created_by_type", ("HUMAN", "SOFTWARE")), name="ck_finding_creator_type"),
        CheckConstraint("(closure_status = 'CLOSED') = (status = 'CLOSED')", name="ck_finding_closure_matches_status"),
        CheckConstraint("status = 'OPEN' OR review_status = 'ACCEPTED'", name="ck_finding_workflow_needs_accepted"),
        CheckConstraint(
            "reviewer_id IS NULL OR (reviewer_id <> created_by_id AND review_status <> 'PENDING_HUMAN_REVIEW')",
            name="ck_finding_reviewer_independent",
        ),
        CheckConstraint(
            "review_status = 'PENDING_HUMAN_REVIEW' OR "
            "(reviewer_id IS NOT NULL AND btrim(coalesce(review_comment, '')) <> '')",
            name="ck_finding_review_recorded",
        ),
        CheckConstraint(
            "closure_status = 'OPEN' OR (closed_by_id IS NOT NULL AND btrim(coalesce(closure_comment, '')) <> '' "
            "AND closed_by_id <> created_by_id AND closed_by_id IS DISTINCT FROM last_responder_id)",
            name="ck_finding_closer_independent",
        ),
        CheckConstraint(
            "loan_record_id IS NULL OR (loan_record_id = loan_id AND branch_id IS NOT NULL)",
            name="ck_finding_loan_link",
        ),
        CheckConstraint(
            "financial_impact IS NULL OR financial_impact = round(financial_impact, 2)",
            name="ck_finding_impact_paise",
        ),
        CheckConstraint(
            "supersedes_finding_id IS NULL OR (supersedes_finding_id <> finding_id "
            "AND btrim(coalesce(supersede_reason, '')) <> '')",
            name="ck_finding_supersede",
        ),
        Index("ix_audit_findings_case_review", "audit_case_id", "review_status"),
        Index("ix_audit_findings_status", "status"),
        Index(
            "uq_audit_findings_supersedes", "supersedes_finding_id", unique=True,
            postgresql_where=text("supersedes_finding_id IS NOT NULL"),
        ),
    )


class FindingEvidence(Base):
    """Append-only evidence snapshot for a finding (UPDATE/DELETE blocked by trigger)."""
    __tablename__ = "finding_evidence"
    evidence_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    finding_id: Mapped[str] = mapped_column(
        ForeignKey("audit_findings.finding_id", ondelete="RESTRICT"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    document_id: Mapped[str | None] = mapped_column(
        ForeignKey("loan_documents.document_id", ondelete="RESTRICT")
    )
    document_sha256: Mapped[str | None] = mapped_column(String(64))
    page: Mapped[int | None] = mapped_column(Integer)
    field_name: Mapped[str | None] = mapped_column(String(120))
    extracted_value: Mapped[str | None] = mapped_column(Text)
    excerpt: Mapped[str | None] = mapped_column(Text)
    extraction_method: Mapped[str | None] = mapped_column(String(120))
    extraction_confidence: Mapped[float | None] = mapped_column(Numeric(4, 3))
    calculation_method: Mapped[str | None] = mapped_column(String(200))
    unrounded_extracted: Mapped[float | None] = mapped_column(Numeric)
    unrounded_calculated: Mapped[float | None] = mapped_column(Numeric)
    unrounded_difference: Mapped[float | None] = mapped_column(Numeric)
    rounding_mode: Mapped[str | None] = mapped_column(String(20))
    rounding_scale: Mapped[int | None] = mapped_column(Integer)
    tolerance: Mapped[float | None] = mapped_column(Numeric)
    row_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    created_by: Mapped[str] = mapped_column(String(120), nullable=False)
    finding: Mapped[AuditFinding] = relationship(back_populates="evidence_items")
    __table_args__ = (
        CheckConstraint(_in("kind", ("EXTRACTION", "CALCULATION")), name="ck_evidence_kind"),
        CheckConstraint("page IS NULL OR page >= 1", name="ck_evidence_page"),
        Index("ix_finding_evidence_doc", "document_id", "document_sha256"),
    )


class AuditEvent(Base):
    __tablename__ = "audit_events"
    event_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    actor_id: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    action: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    resource_type: Mapped[str] = mapped_column(String(80), nullable=False)
    resource_id: Mapped[str | None] = mapped_column(String(120))
    outcome: Mapped[str] = mapped_column(String(30), nullable=False)
    correlation_id: Mapped[str | None] = mapped_column(String(120))
    details: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)
    __table_args__ = (Index("ix_audit_events_resource", "resource_type", "resource_id", "created_at"),)

class BackgroundJob(Base):
    __tablename__ = "background_jobs"

    job_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    document_id: Mapped[str] = mapped_column(
        ForeignKey("loan_documents.document_id", ondelete="RESTRICT"),
        nullable=False, index=True
    )
    job_type: Mapped[str] = mapped_column(String(80), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="QUEUED", server_default="QUEUED", index=True)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3, server_default="3")
    request_id: Mapped[str | None] = mapped_column(String(120))
    result: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict, server_default=text("'{}'"))
    error_code: Mapped[str | None] = mapped_column(String(80))
    error_message: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, server_default=func.now(), nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    dead_letter_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class JobOutbox(Base):
    __tablename__ = "job_outbox"

    outbox_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    # Migration 74eccc0eddd4 created both a UNIQUE constraint and a plain index on job_id.
    job_id: Mapped[str] = mapped_column(
        ForeignKey("background_jobs.job_id", ondelete="CASCADE"), nullable=False
    )
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    publish_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")

    event_type: Mapped[str] = mapped_column(String(80), nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict, server_default=text("'{}'"))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, server_default=func.now(), nullable=False)

    __table_args__ = (UniqueConstraint("job_id"), Index("ix_job_outbox_job_id", "job_id"))
