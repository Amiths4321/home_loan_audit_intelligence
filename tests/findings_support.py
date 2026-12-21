"""Shared seeding helpers for findings tests (real migrated schema)."""
import uuid
from decimal import Decimal

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from src.findings import service as svc
from src.findings.access import actor_from_principal, system_actor
from src.security.rbac import OrgLevel, Principal, UserRole


def uid(prefix=""):
    return prefix + uuid.uuid4().hex[:8]


class World:
    """One branch tree, two loans, a loan-backed case and a loan-less case."""

    def __init__(self, engine):
        self.engine = engine
        s = uid()
        self.b1, self.b2, self.b3 = f"B1-{s}", f"B2-{s}", f"B3-{s}"
        self.z1, self.z2 = f"Z1-{s}", f"Z2-{s}"
        self.r1, self.r2, self.r3 = f"R1-{s}", f"R2-{s}", f"R3-{s}"
        self.loan1, self.loan2 = f"LN1-{s}", f"LN2-{s}"
        self.case_loan, self.case_noloan, self.case_other = f"CASE-A-{s}", f"CASE-N-{s}", f"CASE-O-{s}"
        self.loan_ref_noloan = f"EXT-{s}"
        self.maker_name, self.auditor_name = f"maker.{s}", f"auditor.{s}"
        with Session(engine) as db:
            for b, z, r in ((self.b1, self.z1, self.r1), (self.b2, self.z1, self.r2), (self.b3, self.z2, self.r3)):
                db.execute(text("INSERT INTO branches (branch_id,branch_name,state,region_id,zone_id,city,branch_type,"
                                "active_status,created_at) VALUES (:b,:b,'S',:r,:z,'c','BRANCH','ACTIVE',now())"),
                           {"b": b, "r": r, "z": z})
            for loan, branch in ((self.loan1, self.b1), (self.loan2, self.b2)):
                db.execute(text("INSERT INTO loan_records (loan_id,branch_id,loan_status,source_payload,created_at,updated_at) "
                                "VALUES (:l,:b,'ACTIVE','{}',now(),now())"), {"l": loan, "b": branch})
            db.execute(text("INSERT INTO loan_documents (document_id,loan_id,branch_id,filename,sha256,size_bytes,content_type,"
                            "storage_key,ingestion_status,uploaded_by,created_at) VALUES (:d,:l,:b,'a.pdf',:h,10,'application/pdf','k','INGESTED','u',now())"),
                       {"d": f"DOC-{s}", "l": self.loan1, "b": self.b1, "h": "a" * 64})
            self.doc1 = f"DOC-{s}"
            for case, ref, maker in ((self.case_loan, self.loan1, self.maker_name),
                                     (self.case_noloan, self.loan_ref_noloan, self.maker_name),
                                     (self.case_other, self.loan2, "someone.else")):
                db.execute(text("INSERT INTO audit_cases (case_id,case_name,status,maker,assigned_to,loan_reference,created_at,updated_at) "
                                "VALUES (:c,:c,'Draft',:m,:a,:ref,'t','t')"),
                           {"c": case, "m": maker, "a": self.auditor_name, "ref": ref})
            db.commit()

    # principals ------------------------------------------------------------------
    def principal(self, role, unit, user_id=None, username=""):
        level = {UserRole.NATIONAL_ADMIN: OrgLevel.HEAD_OFFICE, UserRole.HERON_DEVELOPER: OrgLevel.HEAD_OFFICE,
                 UserRole.ZONAL_AUDITOR: OrgLevel.ZONAL_OFFICE, UserRole.REGIONAL_AUDITOR: OrgLevel.REGIONAL_OFFICE}.get(role, OrgLevel.BRANCH)
        return Principal(user_id or uid(role.value.lower() + "-"), role, level, unit, username)

    def actor(self, role, unit, user_id=None, username=""):
        return actor_from_principal(self.principal(role, unit, user_id, username))

    def set_case_status(self, case_id, status):
        with Session(self.engine) as db:
            db.execute(text("UPDATE audit_cases SET status=:s WHERE case_id=:c"), {"s": status, "c": case_id})
            db.commit()


def new_finding(world, **kw):
    base = dict(audit_case_id=world.case_loan, rule_id="CALC-EMI-001", description=f"EMI differs {uid()}",
                severity="High", source_document_name="agreement.pdf", source_page=3, evidence="EMI INR 60,000",
                confidence="0.800", limitations="monthly reducing balance assumed",
                corrective_action="Request lender workings", loan_record_id=world.loan1)
    base.update(kw)
    return svc.NewFinding(**base)


def make_engine(url):
    return create_engine(url)


def required_finding_columns(**overrides):
    """NOT NULL provenance columns for tests that insert AuditFinding rows directly (ORM schema,
    no triggers). Real findings go through src.findings.service which computes content_sha256."""
    cols = dict(source_document_name="fixture.pdf", source_page=1, evidence="fixture evidence", confidence=Decimal("0.500"),
                limitations="fixture", corrective_action="fixture", created_by_id="system:fixture", created_by_type="SOFTWARE",
                content_sha256="0" * 64)
    cols.update(overrides)
    return cols


def seal_finding(session, finding):
    """Flush a directly-inserted AuditFinding and give it its true integrity hash."""
    from src.findings import integrity
    session.add(finding)
    session.flush()
    session.refresh(finding)
    finding.content_sha256 = integrity.content_hash(integrity.row_mapping(finding, integrity.FINDING_HASH_FIELDS))
    session.flush()
    return finding
