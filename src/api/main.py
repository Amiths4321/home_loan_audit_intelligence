"""HeronIDP API with scoped loan access and secure document ingestion."""
import hashlib
from pathlib import Path
from uuid import uuid4
from fastapi import Depends, FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from src.api.finding_workflow import router as finding_workflow_router

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from config.settings import get_settings
from src.db.models import AuditEvent, LoanDocument, LoanRecord
from src.db.repository import list_authorized_loans, scoped_loan_statement
from src.db.session import get_db
from src.security.auth import get_current_principal
from src.security.rbac import (
    Permission, Principal, UserRole, assert_permission,
)

settings = get_settings()

app = FastAPI(
    title=settings.app_name,
    version="0.4.0",
    description=(
        "Bank-wide audit process intelligence platform. "
        "Current API routes implement scoped loan and document audit workflows."
    ),
    docs_url=None if settings.environment == "production" else "/docs",
    redoc_url=None if settings.environment == "production" else "/redoc",
)
app.include_router(finding_workflow_router)

if settings.cors_allowed_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "X-Correlation-ID"],
    )

ALLOWED_DOCUMENT_TYPES = {
    ".pdf": ("application/pdf", lambda b: b.startswith(b"%PDF-")),
    ".zip": (
        "application/zip",
        lambda b: b.startswith((b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")),
    ),
    ".png": ("image/png", lambda b: b.startswith(b"\x89PNG\r\n\x1a\n")),
    ".jpg": ("image/jpeg", lambda b: b.startswith(b"\xff\xd8\xff")),
    ".jpeg": ("image/jpeg", lambda b: b.startswith(b"\xff\xd8\xff")),
    ".tif": ("image/tiff", lambda b: b.startswith((b"II*\x00", b"MM\x00*"))),
    ".tiff": ("image/tiff", lambda b: b.startswith((b"II*\x00", b"MM\x00*"))),
}
CHUNK_SIZE = 1024 * 1024


def _record_event(
    db: Session,
    principal: Principal,
    action: str,
    outcome: str,
    resource_type: str,
    resource_id: str | None = None,
    correlation_id: str | None = None,
) -> None:
    db.add(AuditEvent(
        event_id=str(uuid4()),
        actor_id=principal.user_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        outcome=outcome,
        correlation_id=correlation_id,
        details={},
    ))
    db.commit()


def _loan_payload(row: LoanRecord) -> dict:
    return {
        "loan_id": row.loan_id,
        "branch_id": row.branch_id,
        "loan_status": row.loan_status,
        "sanctioned_amount": (
            str(row.sanctioned_amount)
            if row.sanctioned_amount is not None else None
        ),
        "disbursed_amount": (
            str(row.disbursed_amount)
            if row.disbursed_amount is not None else None
        ),
        "dpd": row.dpd,
    }


@app.get("/health", tags=["System"])
def health_check():
    return {"status": "healthy", "service": "HeronIDP-API"}


@app.get("/ready", tags=["System"])
def readiness_check(db: Session = Depends(get_db)):
    """Return ready only when the configured database accepts a simple query."""
    try:
        db.execute(text("SELECT 1"))
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=503,
            detail="Database readiness check failed",
        ) from exc
    return {
        "status": "ready",
        "checks": {"configuration": "loaded", "database": "connected"},
    }


@app.get("/api/v1/me", tags=["Identity"])
def who_am_i(principal: Principal = Depends(get_current_principal)):
    return {
        "user_id": principal.user_id,
        "role": principal.role.value,
        "org_level": principal.org_level.value,
        "org_unit_id": principal.org_unit_id,
    }


@app.get("/api/v1/loans", tags=["Loans"])
def get_loans(
    request: Request,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    try:
        rows = list_authorized_loans(db, principal, limit=limit, offset=offset)
    except PermissionError:
        _record_event(db, principal, "LOAN_LIST", "DENIED", "LOAN",
                      correlation_id=request.headers.get("X-Correlation-ID"))
        raise HTTPException(status_code=403, detail="Insufficient permission")

    _record_event(db, principal, "LOAN_LIST", "SUCCESS", "LOAN",
                  correlation_id=request.headers.get("X-Correlation-ID"))
    return {"items": [_loan_payload(row) for row in rows],
            "limit": limit, "offset": offset}


@app.get("/api/v1/loans/{loan_id}", tags=["Loans"])
def get_loan(
    loan_id: str,
    request: Request,
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    try:
        stmt = scoped_loan_statement(principal).where(LoanRecord.loan_id == loan_id)
    except PermissionError:
        _record_event(db, principal, "LOAN_READ", "DENIED", "LOAN", loan_id,
                      request.headers.get("X-Correlation-ID"))
        raise HTTPException(status_code=403, detail="Insufficient permission")

    row = db.scalar(stmt)
    if row is None:
        _record_event(db, principal, "LOAN_READ", "DENIED", "LOAN", loan_id,
                      request.headers.get("X-Correlation-ID"))
        raise HTTPException(status_code=404, detail="Loan not found")

    _record_event(db, principal, "LOAN_READ", "SUCCESS", "LOAN", loan_id,
                  request.headers.get("X-Correlation-ID"))
    return _loan_payload(row)


@app.post("/api/v1/loans/{loan_id}/documents", tags=["Documents"], status_code=201)
async def upload_loan_document(
    loan_id: str,
    request: Request,
    file: UploadFile = File(...),
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    """Upload a document into quarantine after permission and loan-scope checks."""
    try:
        assert_permission(principal, Permission.UPLOAD_DOCUMENT)
    except PermissionError:
        _record_event(db, principal, "DOCUMENT_UPLOAD", "DENIED", "DOCUMENT",
                      correlation_id=request.headers.get("X-Correlation-ID"))
        raise HTTPException(status_code=403, detail="Document upload not permitted")

    # Scope comes from the loan and branch rows in the database, not request fields.
    try:
        loan = db.scalar(
            scoped_loan_statement(principal).where(LoanRecord.loan_id == loan_id)
        )
    except PermissionError:
        loan = None

    if loan is None:
        _record_event(db, principal, "DOCUMENT_UPLOAD", "DENIED", "DOCUMENT",
                      loan_id, request.headers.get("X-Correlation-ID"))
        raise HTTPException(status_code=404, detail="Loan not found")

    suffix = Path(file.filename or "").suffix.lower()
    validator = ALLOWED_DOCUMENT_TYPES.get(suffix)
    if validator is None:
        _record_event(db, principal, "DOCUMENT_UPLOAD", "REJECTED", "DOCUMENT",
                      loan_id, request.headers.get("X-Correlation-ID"))
        raise HTTPException(status_code=415, detail="Unsupported document type")

    document_id = str(uuid4())
    storage_root = Path(settings.document_storage_path).resolve()
    quarantine_dir = storage_root / "quarantine"
    quarantine_dir.mkdir(parents=True, exist_ok=True)
    final_path = quarantine_dir / f"{document_id}{suffix}"
    temp_path = quarantine_dir / f".{document_id}.part"

    digest = hashlib.sha256()
    total = 0
    prefix = bytearray()

    try:
        with temp_path.open("xb") as destination:
            while True:
                chunk = await file.read(CHUNK_SIZE)
                if not chunk:
                    break
                total += len(chunk)
                if total > settings.max_upload_bytes:
                    raise HTTPException(status_code=413, detail="Document exceeds upload size limit")
                if len(prefix) < 16:
                    prefix.extend(chunk[:16 - len(prefix)])
                digest.update(chunk)
                destination.write(chunk)

        if total == 0 or not validator[1](bytes(prefix)):
            raise HTTPException(status_code=415, detail="File content does not match its extension")

        temp_path.replace(final_path)
        relative_key = final_path.relative_to(storage_root).as_posix()

        record = LoanDocument(
            document_id=document_id,
            loan_id=loan.loan_id,
            branch_id=loan.branch_id,
            filename=Path(file.filename or "upload").name[:255],
            sha256=digest.hexdigest(),
            size_bytes=total,
            content_type=validator[0],
            storage_key=relative_key,
            ingestion_status="QUARANTINED",
            uploaded_by=principal.user_id,
        )
        db.add(record)
        db.commit()

    except HTTPException:
        db.rollback()
        temp_path.unlink(missing_ok=True)
        final_path.unlink(missing_ok=True)
        _record_event(db, principal, "DOCUMENT_UPLOAD", "REJECTED", "DOCUMENT",
                      loan_id, request.headers.get("X-Correlation-ID"))
        raise
    except IntegrityError:
        db.rollback()
        temp_path.unlink(missing_ok=True)
        final_path.unlink(missing_ok=True)
        _record_event(db, principal, "DOCUMENT_UPLOAD", "REJECTED_DUPLICATE", "DOCUMENT",
                      loan_id, request.headers.get("X-Correlation-ID"))
        raise HTTPException(status_code=409, detail="This document is already registered for the loan")
    except Exception:
        db.rollback()
        temp_path.unlink(missing_ok=True)
        final_path.unlink(missing_ok=True)
        raise
    finally:
        await file.close()

    _record_event(db, principal, "DOCUMENT_UPLOAD", "QUARANTINED", "DOCUMENT",
                  document_id, request.headers.get("X-Correlation-ID"))
    return {
        "document_id": document_id,
        "loan_id": loan.loan_id,
        "branch_id": loan.branch_id,
        "sha256": digest.hexdigest(),
        "size_bytes": total,
        "status": "QUARANTINED",
        "message": "Document received for controlled inspection; it is not yet approved for audit use.",
    }
