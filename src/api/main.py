"""HeronIDP API with scoped loan access and secure document ingestion."""
from src.security import malware_scan
import hashlib
import json
import logging
import tempfile
from pathlib import Path
from uuid import uuid4

from fastapi import Depends, FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from config.settings import get_settings
from src.logging_setup import configure_logging
from src.api.finding_workflow import router as finding_workflow_router
from src.api.ops_endpoints import router as ops_router
from src.api.observability import ObservabilityMiddleware
from src.db.models import AuditEvent, BackgroundJob, JobOutbox, LoanDocument, LoanRecord
from src.db.repository import list_authorized_loans, scoped_loan_statement
from src.db.session import get_db
from src.security.auth import get_current_principal
from src.security.rbac import Permission, Principal, assert_permission
from src.storage.backend import get_storage_backend

settings = get_settings()
configure_logging("api")
logger = logging.getLogger("heronidp.api")
is_production = settings.environment == "production"

app = FastAPI(
    title=settings.app_name,
    version="0.4.0",
    description=(
        "Bank-wide audit process intelligence platform. "
        "Current API routes implement scoped loan and document audit workflows."
    ),
    docs_url=None if is_production else "/docs",
    redoc_url=None if is_production else "/redoc",
    openapi_url=None if is_production else "/openapi.json",
)
app.include_router(finding_workflow_router)
app.include_router(ops_router)

if settings.cors_allowed_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=[
            "Authorization", "Content-Type", "X-Correlation-ID", "X-Request-ID"
        ],
    )
app.add_middleware(ObservabilityMiddleware)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    """Baseline response hardening; the API serves JSON and document metadata only."""
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("Cache-Control", "no-store")
    if is_production:
        response.headers.setdefault(
            "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
        )
    return response


@app.exception_handler(RequestValidationError)
async def request_validation_error_handler(
    request: Request, exc: RequestValidationError
):
    """Do not echo rejected request values, which may contain borrower data."""
    return JSONResponse(
        status_code=422,
        content={
            "error": {
                "code": "VALIDATION_ERROR",
                "message": "Request validation failed.",
            },
            "request_id": getattr(request.state, "request_id", None),
        },
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    """Return a stable, non-sensitive error while retaining a safe request ID."""
    request_id = getattr(request.state, "request_id", None)
    route = request.scope.get("route")
    logger.error(
        json.dumps(
            {
                "event": "api_unhandled_exception",
                "request_id": request_id,
                "route": getattr(route, "path", "<unmatched>"),
                "exception_type": type(exc).__name__,
            },
            separators=(",", ":"),
        )
    )
    return JSONResponse(
        status_code=500,
        content={
            "error": {
                "code": "INTERNAL_SERVER_ERROR",
                "message": "An unexpected error occurred.",
            },
            "request_id": request_id,
        },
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
    db.add(
        AuditEvent(
            event_id=str(uuid4()),
            actor_id=principal.user_id,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            outcome=outcome,
            correlation_id=correlation_id,
            details={},
        )
    )
    db.commit()


def _loan_payload(row: LoanRecord) -> dict:
    return {
        "loan_id": row.loan_id,
        "branch_id": row.branch_id,
        "loan_status": row.loan_status,
        "sanctioned_amount": (
            str(row.sanctioned_amount) if row.sanctioned_amount is not None else None
        ),
        "disbursed_amount": (
            str(row.disbursed_amount) if row.disbursed_amount is not None else None
        ),
        "dpd": row.dpd,
    }


@app.get("/health", tags=["System"])
def health_check():
    """Liveness probe: process is serving HTTP; dependency checks belong in /ready."""
    return {"status": "healthy", "service": "HeronIDP-API"}


@app.get("/ready", tags=["System"])
def readiness_check(
    db: Session = Depends(get_db),
    storage=Depends(get_storage_backend),
):
    """Return ready only when the database and document store are reachable."""
    try:
        db.execute(text("SELECT 1"))
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=503,
            detail="Database readiness check failed",
        ) from exc
    try:
        if not storage.health_check():
            raise RuntimeError("Document store unavailable")
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail="Document storage readiness check failed",
        ) from exc
    return {
        "status": "ready",
        "checks": {
            "configuration": "loaded",
            "database": "connected",
            "document_storage": "connected",
        },
    }


@app.get("/api/v1/me", tags=["Identity"])
def who_am_i(principal: Principal = Depends(get_current_principal)):
    return {
        "user_id": principal.user_id,
        "username": principal.username,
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
    correlation_id = request.headers.get("X-Correlation-ID")
    try:
        rows = list_authorized_loans(db, principal, limit=limit, offset=offset)
    except PermissionError:
        _record_event(
            db, principal, "LOAN_LIST", "DENIED", "LOAN",
            correlation_id=correlation_id,
        )
        raise HTTPException(status_code=403, detail="Insufficient permission")

    _record_event(
        db, principal, "LOAN_LIST", "SUCCESS", "LOAN",
        correlation_id=correlation_id,
    )
    return {
        "items": [_loan_payload(row) for row in rows],
        "limit": limit,
        "offset": offset,
    }


@app.get("/api/v1/loans/{loan_id}", tags=["Loans"])
def get_loan(
    loan_id: str,
    request: Request,
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    correlation_id = request.headers.get("X-Correlation-ID")
    try:
        stmt = scoped_loan_statement(principal).where(LoanRecord.loan_id == loan_id)
    except PermissionError:
        _record_event(
            db, principal, "LOAN_READ", "DENIED", "LOAN", loan_id, correlation_id
        )
        raise HTTPException(status_code=403, detail="Insufficient permission")

    row = db.scalar(stmt)
    if row is None:
        _record_event(
            db, principal, "LOAN_READ", "DENIED", "LOAN", loan_id, correlation_id
        )
        raise HTTPException(status_code=404, detail="Loan not found")

    _record_event(
        db, principal, "LOAN_READ", "SUCCESS", "LOAN", loan_id, correlation_id
    )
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
    correlation_id = request.headers.get("X-Correlation-ID")

    try:
        assert_permission(principal, Permission.UPLOAD_DOCUMENT)
    except PermissionError:
        _record_event(
            db, principal, "DOCUMENT_UPLOAD", "DENIED", "DOCUMENT",
            correlation_id=correlation_id,
        )
        raise HTTPException(status_code=403, detail="Document upload not permitted")

    # Scope comes from the loan and branch rows in the database, not request fields.
    try:
        loan = db.scalar(
            scoped_loan_statement(principal).where(LoanRecord.loan_id == loan_id)
        )
    except PermissionError:
        loan = None

    if loan is None:
        _record_event(
            db, principal, "DOCUMENT_UPLOAD", "DENIED", "DOCUMENT",
            loan_id, correlation_id,
        )
        raise HTTPException(status_code=404, detail="Loan not found")

    suffix = Path(file.filename or "").suffix.lower()
    validator = ALLOWED_DOCUMENT_TYPES.get(suffix)
    if validator is None:
        _record_event(
            db, principal, "DOCUMENT_UPLOAD", "REJECTED", "DOCUMENT",
            loan_id, correlation_id,
        )
        raise HTTPException(status_code=415, detail="Unsupported document type")

    document_id = str(uuid4())
    relative_key = f"quarantine/{document_id}{suffix}"

    # Stage the incoming upload outside the application's document vault.
    temp_dir = tempfile.TemporaryDirectory(prefix="loan-upload-")
    temp_path = Path(temp_dir.name) / "upload.part"

    storage = None
    digest = hashlib.sha256()
    total = 0
    prefix = bytearray()

    def cleanup_uploaded_object() -> None:
        """Best-effort cleanup for an object uploaded before DB failure."""
        if storage is None:
            return
        try:
            if storage.exists(relative_key):
                storage.delete(relative_key)
        except Exception:
            # Do not mask the original upload/database exception.
            pass

    try:
        with temp_path.open("xb") as destination:
            while True:
                chunk = await file.read(CHUNK_SIZE)
                if not chunk:
                    break

                total += len(chunk)
                if total > settings.max_upload_bytes:
                    raise HTTPException(
                        status_code=413,
                        detail="Document exceeds upload size limit",
                    )

                if len(prefix) < 16:
                    prefix.extend(chunk[: 16 - len(prefix)])

                digest.update(chunk)
                destination.write(chunk)

        # Validate before sending anything to the storage backend.
        if total == 0 or not validator[1](bytes(prefix)):
            raise HTTPException(
                status_code=415,
                detail="File content does not match its extension",
            )

        try:
            scan = malware_scan.scan_file(temp_path)
        except malware_scan.ScanUnavailable:
            logger.error("upload rejected: scanner unavailable", extra={"event": "malware_scan_unavailable"})
            raise HTTPException(
                status_code=503,
                detail="Malware scanning unavailable; upload rejected",
            )
        if scan.status == "INFECTED":
            logger.warning("upload rejected: malware detected", extra={"event": "malware_rejected", "signature": scan.signature})
            raise HTTPException(
                status_code=422,
                detail="Upload rejected by malware scan",
            )

        storage = get_storage_backend()

        with temp_path.open("rb") as source:
            storage.put(relative_key, source, content_type=validator[0])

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
        # Parents must exist before children: no relationship() links these
        # tables, so SQLAlchemy would not order the INSERTs (FK errors on PostgreSQL).
        db.flush()

        job_id = str(uuid4())
        outbox_id = str(uuid4())
        request_id = correlation_id or str(uuid4())

        job = BackgroundJob(
            job_id=job_id,
            document_id=document_id,
            job_type="DOCUMENT_OCR",
            status="QUEUED",
            attempt_count=0,
            max_attempts=3,
            request_id=request_id,
        )
        outbox = JobOutbox(
            outbox_id=outbox_id,
            job_id=job_id,
            event_type="DOCUMENT_OCR_REQUESTED",
            payload={
                "job_id": job_id,
                "document_id": document_id,
                "storage_key": relative_key,
                "request_id": request_id,
            },
        )
        db.add(job)
        db.flush()
        db.add(outbox)

        # Commit document, job and outbox atomically.
        db.commit()

    except HTTPException:
        db.rollback()
        cleanup_uploaded_object()
        _record_event(
            db, principal, "DOCUMENT_UPLOAD", "REJECTED", "DOCUMENT",
            loan_id, correlation_id,
        )
        raise

    except IntegrityError:
        db.rollback()
        cleanup_uploaded_object()
        _record_event(
            db, principal, "DOCUMENT_UPLOAD", "REJECTED_DUPLICATE", "DOCUMENT",
            loan_id, correlation_id,
        )
        raise HTTPException(
            status_code=409,
            detail="This document is already registered for the loan",
        )

    except Exception:
        db.rollback()
        cleanup_uploaded_object()
        raise

    finally:
        temp_dir.cleanup()
        await file.close()

    _record_event(
        db, principal, "DOCUMENT_UPLOAD", "QUARANTINED", "DOCUMENT",
        document_id, correlation_id,
    )
    return {
        "document_id": document_id,
        "loan_id": loan.loan_id,
        "branch_id": loan.branch_id,
        "sha256": digest.hexdigest(),
        "job_id": job_id,
        "job_status": "QUEUED",
        "size_bytes": total,
        "status": "QUARANTINED",
        "message": (
            "Document received for controlled inspection; "
            "it is not yet approved for audit use."
        ),
    }


@app.get("/api/v1/jobs/{job_id}", tags=["Jobs"])
def get_job_status(
    job_id: str,
    db: Session = Depends(get_db),
    principal: Principal = Depends(get_current_principal),
):
    job = db.get(BackgroundJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")

    document = db.get(LoanDocument, job.document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Job not found")

    # Apply the same database-backed scope used for loan access.
    try:
        authorized_loan = db.execute(
            scoped_loan_statement(principal).where(
                LoanRecord.loan_id == document.loan_id
            )
        ).scalar_one_or_none()
    except PermissionError:
        authorized_loan = None

    if authorized_loan is None:
        raise HTTPException(status_code=404, detail="Job not found")

    return {
        "job_id": job.job_id,
        "document_id": job.document_id,
        "status": job.status,
        "attempt_count": job.attempt_count,
        "max_attempts": job.max_attempts,
        "created_at": job.created_at,
        "started_at": job.started_at,
        "completed_at": job.completed_at,
        "error_code": job.error_code,
        "error_message": (
            "Document processing failed" if job.status == "DEAD_LETTER" else None
        ),
    }
