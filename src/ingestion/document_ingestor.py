"""Secure Document Ingestion with SHA-256 Integrity Hashing & Metadata Registration."""
import hashlib
from pathlib import Path
from typing import Dict, Any

ALLOWED_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg", ".tiff"}

def compute_sha256(file_bytes: bytes) -> str:
    return hashlib.sha256(file_bytes).hexdigest()

def ingest_document(file_path: str, loan_id: str, branch_code: str) -> Dict[str, Any]:
    path = Path(file_path)
    if path.suffix.lower() not in ALLOWED_EXTENSIONS:
        raise ValueError(f"Unsupported file extension: {path.suffix}")
    if not path.exists():
        raise FileNotFoundError(f"Document not found: {file_path}")

    raw_bytes = path.read_bytes()
    doc_hash = compute_sha256(raw_bytes)
    return {
        "loan_id": loan_id,
        "branch_code": branch_code,
        "filename": path.name,
        "sha256": doc_hash,
        "size_bytes": len(raw_bytes),
        "status": "INGESTED"
    }
