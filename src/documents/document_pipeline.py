from pathlib import Path
import re

import fitz
import pandas as pd

try:
    from PIL import Image
    import pytesseract
    OCR_AVAILABLE = True
except ImportError:
    OCR_AVAILABLE = False


INPUT_DIR = Path("data/raw/documents")
OUTPUT_DIR = Path("data/processed/documents")

# Update this if Tesseract is installed in a different location.
TESSERACT_EXE = Path(
    r"C:\Program Files\Tesseract-OCR\tesseract.exe"
)

if OCR_AVAILABLE and TESSERACT_EXE.exists():
    pytesseract.pytesseract.tesseract_cmd = str(TESSERACT_EXE)


def normalize(text):
    text = text.replace("\x00", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def classify_document(text, filename):
    sample = (filename + " " + text[:5000]).lower()

    patterns = {
        "SANCTION_LETTER": [
            "sanction letter", "loan sanctioned", "sanction amount"
        ],
        "KYC_DOCUMENT": [
            "identity proof", "aadhaar", "pan card", "know your customer"
        ],
        "VALUATION_REPORT": [
            "valuation report", "market value", "fair market value"
        ],
        "LEGAL_REPORT": [
            "legal opinion", "title verification", "title search"
        ],
        "DISBURSEMENT_DOCUMENT": [
            "disbursement", "payment instruction", "release of loan"
        ],
        "INCOME_DOCUMENT": [
            "salary slip", "form 16", "income tax return", "net salary"
        ],
        "BANK_STATEMENT": [
            "account statement", "opening balance", "closing balance"
        ],
    }

    for document_type, keywords in patterns.items():
        if any(keyword in sample for keyword in keywords):
            return document_type

    return "UNKNOWN"


def extract_fields(text):
    fields = {}

    patterns = {
        "loan_account_number": [
            r"(?:loan account|account no\.?|loan a/c)\s*[:\-]?\s*([A-Z0-9/-]{5,25})"
        ],
        "applicant_name": [
            r"(?:applicant name|borrower name|customer name)\s*[:\-]?\s*([A-Z][A-Z .'-]{2,80})"
        ],
        "sanctioned_amount": [
            r"(?:sanctioned amount|loan amount|amount sanctioned)\s*[:\-]?\s*(?:INR|Rs\.?|₹)?\s*([\d,]+(?:\.\d{1,2})?)"
        ],
        "property_value": [
            r"(?:property value|market value|valuation amount)\s*[:\-]?\s*(?:INR|Rs\.?|₹)?\s*([\d,]+(?:\.\d{1,2})?)"
        ],
        "document_date": [
            r"(?:date|dated)\s*[:\-]?\s*(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})"
        ],
        "pan_number": [
            r"\b([A-Z]{5}[0-9]{4}[A-Z])\b"
        ],
    }

    for field, expressions in patterns.items():
        for expression in expressions:
            match = re.search(expression, text, re.IGNORECASE)
            if match:
                value = match.group(1).strip()
                if field in {"sanctioned_amount", "property_value"}:
                    value = value.replace(",", "")
                fields[field] = value
                break

    return fields


def extract_pdf(pdf_path):
    page_results = []
    full_text = []
    ocr_used = False
    errors = []

    try:
        with fitz.open(pdf_path) as document:
            if document.is_encrypted:
                return {
                    "status": "UNABLE_TO_READ",
                    "text": "",
                    "pages": [],
                    "error": "Encrypted PDF",
                    "ocr_used": False,
                }

            if len(document) == 0:
                return {
                    "status": "UNABLE_TO_READ",
                    "text": "",
                    "pages": [],
                    "error": "PDF contains no pages",
                    "ocr_used": False,
                }

            for page_number, page in enumerate(document, start=1):
                page_text = normalize(page.get_text("text"))

                # OCR only when native text extraction is insufficient.
                if len(page_text) < 30:
                    if OCR_AVAILABLE and TESSERACT_EXE.exists():
                        try:
                            pixmap = page.get_pixmap(
                                matrix=fitz.Matrix(2, 2),
                                alpha=False
                            )
                            image = Image.frombytes(
                                "RGB",
                                [pixmap.width, pixmap.height],
                                pixmap.samples
                            )
                            page_text = normalize(
                                pytesseract.image_to_string(image)
                            )
                            ocr_used = True
                        except Exception as exc:
                            errors.append(
                                f"Page {page_number} OCR failed ({type(exc).__name__})"
                            )
                    else:
                        errors.append(
                            f"Page {page_number} requires OCR"
                        )

                page_results.append({
                    "page_number": page_number,
                    "text": page_text,
                    "characters": len(page_text),
                })

                full_text.append(
                    f"\n--- PAGE {page_number} ---\n{page_text}"
                )

    except Exception as exc:
        return {
            "status": "ERROR",
            "text": "",
            "pages": [],
            "error": f"PDF extraction failed ({type(exc).__name__})",
            "ocr_used": False,
        }

    combined_text = "\n".join(full_text).strip()

    if len(combined_text) < 50:
        status = "OCR_REQUIRED"
    elif errors:
        status = "PARTIALLY_EXTRACTED"
    else:
        status = "TEXT_EXTRACTED"

    return {
        "status": status,
        "text": combined_text,
        "pages": page_results,
        "error": "; ".join(errors) if errors else None,
        "ocr_used": ocr_used,
    }


def process_documents():
    # This offline prototype writes extracted borrower fields and OCR text to
    # local CSV/TXT files. Keep it unavailable in production deployments.
    from config.settings import get_settings

    if get_settings().environment == "production":
        raise RuntimeError(
            "The offline document pipeline is disabled in production; use the controlled API worker."
        )

    INPUT_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    manifest = []
    extracted_fields = []

    pdf_files = sorted(INPUT_DIR.glob("*.pdf"))

    for pdf_path in pdf_files:
        result = extract_pdf(pdf_path)
        document_type = classify_document(
            result["text"], pdf_path.name
        )
        fields = extract_fields(result["text"])

        text_path = OUTPUT_DIR / f"{pdf_path.stem}.txt"
        if result["text"]:
            text_path.write_text(
                result["text"], encoding="utf-8"
            )

        manifest.append({
            "file_name": pdf_path.name,
            "document_type": document_type,
            "status": result["status"],
            "ocr_used": result["ocr_used"],
            "page_count": len(result["pages"]),
            "extracted_characters": len(result["text"]),
            "error": result["error"],
            "text_file": str(text_path) if result["text"] else None,
        })

        for page in result["pages"]:
            page_fields = extract_fields(page["text"])
            for field_name, field_value in page_fields.items():
                extracted_fields.append({
                    "file_name": pdf_path.name,
                    "document_type": document_type,
                    "page_number": page["page_number"],
                    "field": field_name,
                    "extracted_value": field_value,
                    "verification_status": "PENDING_REVIEW",
                })

    pd.DataFrame(manifest).to_csv(
        OUTPUT_DIR / "document_manifest.csv", index=False
    )

    pd.DataFrame(extracted_fields).to_csv(
        OUTPUT_DIR / "extracted_fields.csv", index=False
    )

    print("\nDOCUMENT PIPELINE COMPLETE")
    print("PDF files:", len(manifest))
    print("Manifest:", OUTPUT_DIR / "document_manifest.csv")
    print("Fields:", OUTPUT_DIR / "extracted_fields.csv")


if __name__ == "__main__":
    process_documents()
