import json
import hashlib
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from celery.exceptions import Retry

from src.db.models import BackgroundJob, LoanDocument
from src.db.session import get_session_factory
from src.documents.extraction import analyse_document
from src.storage.backend import get_storage_backend
from src.security.data_encryption import encrypt_json
from src.workers.celery_app import celery_app


def _log_event(
    request_id: str,
    operation: str,
    outcome: str,
    start_time: float,
    **extra: object,
) -> None:
    payload = {
        "request_id": request_id,
        "operation": operation,
        "outcome": outcome,
        "duration_ms": round((time.perf_counter() - start_time) * 1000, 2),
        **extra,
    }
    print(json.dumps(payload, default=str), flush=True)


def verify_stored_bytes(raw_bytes: bytes, expected_sha256: str | None) -> bool:
    """True when the bytes match the checksum recorded at upload. No record means nothing to compare."""
    if not expected_sha256:
        return True
    return hashlib.sha256(raw_bytes).hexdigest() == expected_sha256.lower()


def _run_ocr_payload(filename: str, raw_bytes: bytes) -> dict:
    """Analyse one document with the same pipeline the dashboard uses (src.documents.extraction)."""
    outcome = analyse_document(filename or "document.pdf", raw_bytes)
    row = outcome["row"]
    fields = outcome["details"]
    return {
        "engine_hook": "src.documents.extraction.analyse_document",
        "ocr_status": row.get("OCR status", "UNKNOWN"),
        "scan_status": row.get("Scan status", "UNKNOWN"),
        "document_type": row.get("Document type"),
        "overall_confidence": row.get("Keyword score", 0.0),
        "extraction_method": row.get("OCR status"),
        "extracted_field_count": len(fields),
        "extracted_fields_encrypted": encrypt_json({"fields": fields}),
        "review_required": not str(row.get("Scan status", "")).startswith("Scanned"),
    }


@celery_app.task(
    name="src.workers.tasks.process_document_ocr",
    bind=True,
    acks_late=True,
    reject_on_worker_lost=True,
    max_retries=3,
    time_limit=300,
    soft_time_limit=240,
)
def process_document_ocr(
    self,
    document_id: str,
    storage_key: str,
    request_id: str = "unknown",
    job_id: str | None = None,
) -> dict:
    t0 = time.perf_counter()
    storage = get_storage_backend()
    SessionFactory = get_session_factory()

    # 1. Claim the job in PostgreSQL.
    if job_id:
        with SessionFactory.begin() as db:
            job = db.get(BackgroundJob, job_id, with_for_update=True)

            if not job:
                return {"status": "job_not_found", "job_id": job_id}

            if job.status in ("SUCCEEDED", "DEAD_LETTER"):
                return {"status": "duplicate_ignored", "job_id": job_id}

            # A recent PROCESSING job may belong to another worker.
            # Retry delivery rather than acknowledging it and losing recovery.
            if (
                job.status == "PROCESSING"
                and job.lease_until is not None
                and job.lease_until > datetime.now(timezone.utc)
            ):
                raise self.retry(countdown=60, max_retries=3)

            if job.attempt_count >= job.max_attempts:
                now = datetime.now(timezone.utc)
                job.status = "DEAD_LETTER"
                job.dead_letter_at = now
                job.completed_at = now
                job.error_code = "MAX_ATTEMPTS_EXCEEDED"
                job.error_message = "Document processing could not be completed."
                return {"status": "dead_letter", "job_id": job_id}

            job.status = "PROCESSING"
            job.attempt_count += 1
            job.started_at = datetime.now(timezone.utc)
            job.lease_until = datetime.now(timezone.utc) + timedelta(minutes=10)
            job.error_code = None
            job.error_message = None

    try:
        # 2. Verify the stored document.
        if not storage.exists(storage_key):
            if job_id:
                with SessionFactory.begin() as db:
                    job = db.get(BackgroundJob, job_id, with_for_update=True)
                    if job:
                        now = datetime.now(timezone.utc)
                        job.status = "DEAD_LETTER"
                        job.dead_letter_at = now
                        job.completed_at = now
                        job.error_code = "DOCUMENT_OBJECT_MISSING"
                        job.error_message = "The stored document is unavailable."

            _log_event(
                request_id,
                "process_document_ocr",
                "MISSING_OBJECT",
                t0,
                document_id=document_id,
                storage_key=storage_key,
            )
            return {"document_id": document_id, "status": "missing"}

        # 3. Execute OCR.
        raw_bytes = storage.get_bytes(storage_key)
        with SessionFactory() as db:
            recorded = db.get(LoanDocument, document_id)
            expected_sha256 = recorded.sha256 if recorded else None
        if not verify_stored_bytes(raw_bytes, expected_sha256):
            # The stored object no longer matches what was uploaded. Do not analyse it, and do not retry.
            if job_id:
                with SessionFactory.begin() as db:
                    job = db.get(BackgroundJob, job_id, with_for_update=True)
                    if job:
                        job.status = "DEAD_LETTER"
                        job.dead_letter_at = datetime.now(timezone.utc)
                        job.completed_at = job.dead_letter_at
                        job.error_code = "HASH_MISMATCH"
                        job.error_message = "Stored document does not match its recorded checksum."
            _log_event(request_id, "process_document_ocr", "INTEGRITY_FAILED", t0, document_id=document_id)
            return {"document_id": document_id, "status": "integrity_failed"}
        filename = storage_key.rsplit("/", 1)[-1]
        metrics = _run_ocr_payload(filename, raw_bytes)

        # 4. Mark successful.
        if job_id:
            with SessionFactory.begin() as db:
                job = db.get(BackgroundJob, job_id, with_for_update=True)
                if job:
                    job.status = "SUCCEEDED"
                    job.lease_until = None
                    job.result = metrics
                    job.completed_at = datetime.now(timezone.utc)
                    job.next_retry_at = None
                    job.error_code = None
                    job.error_message = None

        _log_event(
            request_id,
            "process_document_ocr",
            "SUCCESS",
            t0,
            document_id=document_id,
            storage_key=storage_key,
            byte_length=len(raw_bytes),
            attempt=self.request.retries + 1,
            **{key: value for key, value in metrics.items() if key != 'extracted_fields_encrypted'},
        )

        return {
            "document_id": document_id,
            "job_id": job_id,
            "status": "processed",
            "byte_length": len(raw_bytes),
            **{key: value for key, value in metrics.items() if key != 'extracted_fields_encrypted'},
        }

    except Exception as exc:
        # Do not treat Celery's retry signal as a processing failure.
        if isinstance(exc, Retry):
            raise

        _log_event(
            request_id,
            "process_document_ocr",
            "FAILED",
            t0,
            document_id=document_id,
            storage_key=storage_key,
            error_type=type(exc).__name__,
        )

        delay = 30
        should_retry = False

        if job_id:
            with SessionFactory.begin() as db:
                job = db.get(BackgroundJob, job_id, with_for_update=True)

                if job:
                    now = datetime.now(timezone.utc)
                    should_retry = job.attempt_count < job.max_attempts

                    if should_retry:
                        delay = min(30 * (2 ** (job.attempt_count - 1)), 300)
                        job.status = "QUEUED"
                        job.lease_until = None
                        job.next_retry_at = now + timedelta(seconds=delay)
                        job.error_code = "PROCESSING_RETRY"
                        job.error_message = "Document processing encountered an error."
                    else:
                        job.status = "DEAD_LETTER"
                        
                        job.dead_letter_at = now
                        job.lease_until = None
                        job.completed_at = now
                        job.error_code = "PROCESSING_FAILED"
                        job.error_message = "Document processing could not be completed."
                        job.dead_letter_at = now
                        job.completed_at = now
                        job.error_code = "PROCESSING_FAILED"
                        job.error_message = "Document processing could not be completed."
        else:
            should_retry = self.request.retries < 2

        if should_retry:
            raise self.retry(exc=exc, countdown=delay, max_retries=3)

        raise