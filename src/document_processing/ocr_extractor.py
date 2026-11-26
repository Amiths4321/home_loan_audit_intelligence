"""Traceable home-loan document text and evidence extraction."""
from __future__ import annotations
import hashlib
import re
from pathlib import Path
from typing import Any, Dict, Optional

DOCUMENT_TYPES = {
    "SANCTION_LETTER": ("sanction", "loan sanction", "sanctioned amount", "sanction letter"),
    "KYC_DOCUMENT": ("aadhaar", "pan card", "know your customer", "kyc"),
    "LEGAL_REPORT": ("legal scrutiny", "title search", "encumbrance", "legal opinion"),
    "VALUATION_REPORT": ("valuation report", "market value", "realizable value", "property valuation"),
    "INSURANCE_DOCUMENT": ("insurance policy", "policy number", "sum insured", "insurer"),
    "REPAYMENT_STATEMENT": ("repayment schedule", "emi", "installment", "loan statement"),
    "PROPERTY_DOCUMENT": ("sale deed", "agreement for sale", "property schedule", "conveyance deed"),
}

# Longest/more-specific labels come first to prevent "loan account" matching
# the word "number" in "loan account number".
FIELD_PATTERNS = {
    "loan_account_number": [
        r"(?:loan\s+account\s+number|loan\s+a/c|account\s+number|account\s+no\.?)\s*[:\-]?\s*([A-Z0-9][A-Z0-9\/\-]{4,29})"
    ],
    "sanctioned_amount": [
        r"(?:sanctioned amount|loan amount|amount sanctioned)\s*[:\-]?\s*(?:INR|Rs\.?|₹)?\s*([\d,]+(?:\.\d{1,2})?)"
    ],
    "property_value": [
        r"(?:property value|market value|valuation value)\s*[:\-]?\s*(?:INR|Rs\.?|₹)?\s*([\d,]+(?:\.\d{1,2})?)"
    ],
    "sanction_date": [
        r"(?:sanction date|date of sanction)\s*[:\-]?\s*(\d{1,2}[\/\-]\d{1,2}[\/\-]\d{2,4}|\d{4}-\d{2}-\d{2})"
    ],
    "borrower_name": [
        r"(?:borrower name|applicant name|name of applicant)\s*[:\-]?\s*([A-Z][A-Za-z .'-]{2,80})"
    ],
}

def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()

def classify_document(raw_text: str) -> Dict[str, Any]:
    text = (raw_text or "").lower()
    scores = {kind: sum(1 for term in terms if term in text) for kind, terms in DOCUMENT_TYPES.items()}
    best = max(scores, key=scores.get) if scores else None
    if not best or scores[best] == 0:
        return {"document_type": "UNKNOWN", "confidence": 0.0, "status": "UNABLE_TO_CHECK"}
    total_hits = sum(scores.values())
    confidence = min(0.95, 0.55 + 0.10 * scores[best] + 0.03 * max(0, scores[best] - 1))
    if total_hits > scores[best]:
        confidence = max(0.40, confidence - 0.08)
    return {"document_type": best, "confidence": round(confidence, 2), "status": "CLASSIFIED"}

def extract_structured_evidence(raw_text: str) -> Dict[str, Any]:
    text = raw_text or ""
    fields: Dict[str, Any] = {}
    for field, patterns in FIELD_PATTERNS.items():
        match = next((m for pattern in patterns if (m := re.search(pattern, text, re.IGNORECASE))), None)
        if match:
            fields[field] = {
                "value": match.group(1).strip(), "confidence": 0.80,
                "status": "REQUIRES_HUMAN_VALIDATION", "source_method": "REGEX_TEXT_EXTRACTION",
            }
        else:
            fields[field] = {
                "value": None, "confidence": 0.0,
                "status": "UNABLE_TO_CHECK", "source_method": "REGEX_TEXT_EXTRACTION",
            }
    return fields

def extract_text_from_file(path: str | Path) -> Dict[str, Any]:
    file_path = Path(path)
    suffix = file_path.suffix.lower()
    if not file_path.is_file():
        return {"text": "", "status": "UNABLE_TO_CHECK", "reason": "FILE_NOT_FOUND"}
    try:
        if suffix == ".pdf":
            try:
                import fitz
            except ImportError:
                return {"text": "", "status": "UNABLE_TO_CHECK", "reason": "PYMUPDF_NOT_INSTALLED"}
            with fitz.open(file_path) as pdf:
                text = "\n".join(page.get_text("text") for page in pdf).strip()
            if text:
                return {"text": text, "status": "TEXT_EXTRACTED", "method": "PDF_TEXT_LAYER"}
            return {"text": "", "status": "UNABLE_TO_CHECK", "reason": "SCANNED_PDF_REQUIRES_OCR"}
        if suffix in {".png", ".jpg", ".jpeg", ".tif", ".tiff"}:
            try:
                from PIL import Image
                import pytesseract
            except ImportError:
                return {"text": "", "status": "UNABLE_TO_CHECK", "reason": "PILLOW_OR_PYTESSERACT_NOT_INSTALLED"}
            text = pytesseract.image_to_string(Image.open(file_path)).strip()
            if text:
                return {"text": text, "status": "TEXT_EXTRACTED", "method": "TESSERACT_OCR"}
            return {"text": "", "status": "UNABLE_TO_CHECK", "reason": "OCR_RETURNED_NO_TEXT"}
        return {"text": "", "status": "UNABLE_TO_CHECK", "reason": "UNSUPPORTED_FILE_TYPE"}
    except Exception as exc:
        return {"text": "", "status": "UNABLE_TO_CHECK", "reason": f"EXTRACTION_ERROR:{type(exc).__name__}"}

def extract_document_fields(doc_metadata: Dict[str, Any], raw_text: str = "") -> Dict[str, Any]:
    clean_text = raw_text.strip() if isinstance(raw_text, str) else ""
    if not clean_text:
        return {
            "doc_hash": doc_metadata.get("sha256"), "extracted_fields": {},
            "overall_confidence": 0.0, "document_type": "UNKNOWN",
            "status": "UNABLE_TO_CHECK", "review_required": True,
        }
    classification = classify_document(clean_text)
    fields = extract_structured_evidence(clean_text)
    present = [item["confidence"] for item in fields.values() if item["value"] is not None]
    overall = round(sum(present) / len(present), 2) if present else 0.0
    return {
        "doc_hash": doc_metadata.get("sha256"), "extracted_fields": fields,
        "overall_confidence": overall, "document_type": classification["document_type"],
        "classification_confidence": classification["confidence"],
        "status": "EXTRACTED" if present else "UNABLE_TO_CHECK",
        "review_required": True, "human_validation_required": True,
    }

def process_document(path: str | Path, doc_metadata: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    metadata = dict(doc_metadata or {})
    try:
        actual_hash = sha256_file(path)
    except OSError:
        return {"status": "UNABLE_TO_CHECK", "reason": "FILE_NOT_ACCESSIBLE", "review_required": True}
    supplied_hash = metadata.get("sha256")
    if supplied_hash and supplied_hash.lower() != actual_hash:
        return {"status": "UNABLE_TO_CHECK", "reason": "HASH_MISMATCH", "doc_hash": actual_hash, "review_required": True}
    metadata["sha256"] = actual_hash
    extraction = extract_text_from_file(path)
    if extraction["status"] != "TEXT_EXTRACTED":
        return {
            "doc_hash": actual_hash, "status": "UNABLE_TO_CHECK",
            "reason": extraction.get("reason", extraction["status"]),
            "extracted_fields": {}, "overall_confidence": 0.0, "review_required": True,
        }
    result = extract_document_fields(metadata, extraction["text"])
    result["extraction_method"] = extraction.get("method")
    result["source_file_name"] = Path(path).name
    return result
