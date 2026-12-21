"""HISTORICAL. Produced docs/ocr_comparison/results.csv before the old API pipeline was removed.

It imports src/document_processing/ocr_extractor.py, which no longer exists, so it cannot run as-is.
"""
"""Compare the dashboard scanner (scan_uploaded_zip) with the API/worker pipeline (process_document).

Read-only: reads the sample files, writes a CSV next to this script. Run from the project root:
    python docs/ocr_comparison/compare_pipelines.py "<samples folder>"
"""
import csv
import io
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

SAMPLES = Path(sys.argv[1])
FILES = [
    "HeronIDP_Sample_Loan_Agreement.pdf",
    "HeronIDP_Sample_Sanction_Letter.pdf",
    "HeronIDP_Sample_Repayment_Schedule.pdf",
    "Scanned Sample Invoice - Precision Tools.pdf",
    "Sample Invoice 1 - Apex Solutions.pdf",
    "PDF Bank Statement - HDFC Bank.pdf",
    "Image Receipt Invoice - QuickMart Supplies.pdf",
    "ContractIQ_Sample_Service_Agreement.pdf",
]


def dashboard(name, data):
    import app_v3_themed as app
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(name, data)
    details, pdfs = [], {}
    df = app.scan_uploaded_zip(buf.getvalue(), details, pdfs)
    row = df.iloc[0].to_dict()
    text = app.extract_document_text(name, data)[0] if hasattr(app, "extract_document_text") else ""
    return {
        "dash_doc_type": row.get("Document type"),
        "dash_ocr_status": row.get("OCR status"),
        "dash_chars": int(row.get("OCR character count") or 0),
        "dash_fields": len({d.get("Field") for d in details if d.get("Document") == name}),
    }


def api_pipeline(name, data):
    from src.document_processing.ocr_extractor import extract_text_from_file, process_document
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / name
        path.write_bytes(data)
        text = extract_text_from_file(path)
        result = process_document(path)
    return {
        "api_doc_type": result.get("document_type"),
        "api_status": result.get("status"),
        "api_reason": result.get("reason", ""),
        "api_chars": len((text.get("text") or "").strip()),
        "api_fields": len(result.get("extracted_fields") or {}),
    }


def main():
    out = ROOT / "docs" / "ocr_comparison" / "results.csv"
    rows = []
    for name in FILES:
        path = SAMPLES / name
        if not path.exists():
            rows.append({"file": name, "error": "missing"})
            continue
        data = path.read_bytes()
        rec = {"file": name}
        for fn in (dashboard, api_pipeline):
            try:
                rec.update(fn(name, data))
            except Exception as exc:
                rec[f"{fn.__name__}_error"] = type(exc).__name__
        rows.append(rec)
        print("done:", name, flush=True)
    keys = sorted({k for r in rows for k in r}, key=lambda k: (k != "file", k))
    with out.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)
    print("wrote", out)


if __name__ == "__main__":
    main()
