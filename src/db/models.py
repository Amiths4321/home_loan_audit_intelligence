"""SQLAlchemy persistence models for HeronIDP.

These models store synthetic/de-identified audit data. Production migrations,
bank-approved retention, encryption, and database-level access controls remain
deployment responsibilities.
"""
from datetime import datetime, timezone
from sqlalchemy import (
    Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer,
    Numeric, String, Text, UniqueConstraint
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
    findings: Mapped[list["AuditFinding"]] = relationship(back_populates="loan")
    __table_args__ = (
        CheckConstraint("dpd IS NULL OR dpd >= 0", name="ck_loan_dpd_nonnegative"),
        Index("ix_loan_status_branch", "loan_status", "branch_id"),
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

class AuditFinding(Base):
    __tablename__ = "audit_findings"
    finding_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    loan_id: Mapped[str] = mapped_column(ForeignKey("loan_records.loan_id", ondelete="RESTRICT"), nullable=False, index=True)
    branch_id: Mapped[str] = mapped_column(ForeignKey("branches.branch_id", ondelete="RESTRICT"), nullable=False, index=True)
    rule_id: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    outcome: Mapped[str] = mapped_column(String(30), nullable=False)
    severity: Mapped[str] = mapped_column(String(30), nullable=False, default="MEDIUM")
    observation: Mapped[str] = mapped_column(Text, nullable=False, default="")
    requires_human_signoff: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="OPEN")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    loan: Mapped[LoanRecord] = relationship(back_populates="findings")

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
