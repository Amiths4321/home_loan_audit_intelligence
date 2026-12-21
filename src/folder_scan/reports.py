"""Audit classification and downloadable reports (CSV, Excel, PDF) for a folder-scan job.

Technical processing failures (scanner errors, unreadable files) are reported separately from
document audit findings (missing metadata, empty documents, duplicates, unsupported formats,
encrypted PDFs). Reports never include extracted text or file contents.
"""
from __future__ import annotations

import csv
import io
from datetime import datetime, timezone

UNKNOWN_TYPES = {"", "unknown / review", "unclassified", "not scanned", "unknown"}
COLUMNS = [
    "File Name", "Relative Path", "File Type", "File Size (bytes)", "Last Modified (source)",
    "Processing Status", "OCR Status", "Text Characters", "Document Type", "Metadata Status",
    "Duplicate Status", "Audit Status", "Finding Category", "Remarks", "SHA-256",
]


def classify(f: dict) -> dict:
    """Return the audit fields for one file. Pure function of the stored job record."""
    processing = {"FAILED": "Failed", "SCANNED": "Success", "NOT_SCANNED": "Not scanned"}.get(f["scan_status"], "Pending")
    duplicate = "Duplicate" if f.get("duplicate_of") else "Unique"
    remarks, category = [], "None"
    status = "Passed"

    if f["discovery_status"] == "Unreadable":
        status, category = "Failed", "Document finding: unreadable"
        remarks.append(f"File could not be read ({f.get('error_code') or 'access denied'})")
    elif f["discovery_status"] == "Empty":
        status, category = "Failed", "Document finding: empty"
        remarks.append("File is empty (0 bytes)")
    elif f["discovery_status"] == "Unsupported":
        status, category = "Review Required", "Document finding: unsupported format"
        remarks.append("Format not supported by the scanner; not scanned")
    elif f.get("duplicate_of"):
        status, category = "Review Required", "Document finding: duplicate"
        remarks.append(f"Identical content to {f['duplicate_of']}; scanned once only")
    elif f["scan_status"] == "FAILED":
        status, category = "Review Required", "Technical failure"
        remarks.append(f"Processing failed ({f.get('error_code') or 'unknown'}); not a document finding")
    elif f.get("error_code") == "OCR_NEEDS_REVIEW":
        status, category = "Review Required", "Document finding: OCR needs review"
        remarks.append("OCR needed fallback or manual verification of extracted text")
    elif f.get("error_code") == "LOW_RESOLUTION":
        status, category = "Review Required", "Document finding: low scan resolution"
        remarks.append("Source scan resolution is too low for reliable OCR; rescan at 300 DPI")
    elif f.get("error_code") == "ENCRYPTED_PDF":
        status, category = "Review Required", "Document finding: encrypted PDF"
        remarks.append("Encrypted or password-protected; content not read")
    elif f.get("text_characters", 0) == 0:
        status, category = "Failed", "Document finding: no text extracted"
        remarks.append("OCR returned no text; document may be blank or unreadable")
    elif str(f.get("document_type", "")).strip().lower() in UNKNOWN_TYPES:
        status, category = "Review Required", "Document finding: metadata incomplete"
        remarks.append("Document type could not be identified")

    metadata = "Complete" if (f["scan_status"] == "SCANNED" and str(f.get("document_type", "")).strip().lower() not in UNKNOWN_TYPES
                              and f.get("text_characters", 0) > 0) else "Incomplete"
    ocr = f.get("ocr_status") or ("Failed" if f["scan_status"] == "FAILED" else "Not applicable")
    return {
        "File Name": f["name"], "Relative Path": f["relative_path"], "File Type": f["extension"],
        "File Size (bytes)": f["size_bytes"], "Last Modified (source)": f["modified"],
        "Processing Status": processing, "OCR Status": ocr, "Text Characters": f.get("text_characters", 0),
        "Document Type": f.get("document_type") or "", "Metadata Status": metadata,
        "Duplicate Status": duplicate, "Audit Status": status, "Finding Category": category,
        "Remarks": "; ".join(remarks) or "No issues", "SHA-256": f.get("sha256", ""),
    }


def summarise(job: dict) -> dict:
    rows = [classify(f) for f in job["files"]]
    s = job["summary"]
    return {
        "files_discovered": s["files_found"],
        "supported": s["supported"],
        "successfully_scanned": sum(r["Processing Status"] == "Success" for r in rows),
        "failed_processing": sum(r["Processing Status"] == "Failed" for r in rows),
        "unreadable": s["unreadable"],
        "unsupported": s["unsupported"],
        "empty": s["empty"],
        "duplicates": s["duplicates"],
        "requiring_review": sum(r["Audit Status"] == "Review Required" for r in rows),
        "audit_failed": sum(r["Audit Status"] == "Failed" for r in rows),
        "audit_passed": sum(r["Audit Status"] == "Passed" for r in rows),
    }, rows


def _safe(value) -> str:
    """Neutralise spreadsheet formulas in any text cell."""
    text = str(value)
    return ("'" + text) if text[:1] in "=+-@" else text


def _header(job: dict) -> list[tuple[str, str]]:
    return [
        ("Report", "HeronIDP Local Folder Audit"),
        ("Generated (UTC)", datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")),
        ("Scan job ID", job["job_id"]),
        ("Selected folder", job["folder"]),
        ("Include subfolders", "Yes" if job["recursive"] else "No"),
        ("Requested by", job["requested_by"]),
        ("Job status", job["status"]),
    ]


def to_csv(job: dict) -> bytes:
    _, rows = summarise(job)
    buf = io.StringIO()
    writer = csv.writer(buf)
    for k, v in _header(job):
        writer.writerow([f"# {k}", _safe(v)])
    writer.writerow([])
    writer.writerow(COLUMNS)
    for r in rows:
        # Neutralise spreadsheet formulas in any text cell.
        writer.writerow([("'" + v) if isinstance(v, str) and v[:1] in "=+-@" else v for v in (r[c] for c in COLUMNS)])
    return buf.getvalue().encode("utf-8-sig")


def to_xlsx(job: dict) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font
    stats, rows = summarise(job)
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    for k, v in _header(job):
        ws.append([k, _safe(v)])
    ws.append([])
    ws.append(["Statistic", "Value"])
    for k, v in stats.items():
        ws.append([k.replace("_", " ").capitalize(), v])
    ws.column_dimensions["A"].width = 28
    ws.column_dimensions["B"].width = 90
    for cell in ws["A"]:
        cell.font = Font(bold=True)
    docs = wb.create_sheet("Documents")
    docs.append(COLUMNS)
    for c in docs[1]:
        c.font = Font(bold=True)
    for r in rows:
        docs.append([("'" + v) if isinstance(v, str) and v[:1] in "=+-@" else v for v in (r[c] for c in COLUMNS)])
    for col, width in zip("ABCDEFGHIJKLMNO", [32, 40, 10, 14, 26, 16, 22, 14, 26, 16, 14, 16, 34, 60, 66]):
        docs.column_dimensions[col].width = width
    docs.freeze_panes = "A2"
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def to_pdf(job: dict) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    stats, rows = summarise(job)
    styles = getSampleStyleSheet()
    out = io.BytesIO()
    doc = SimpleDocTemplate(out, pagesize=landscape(A4), leftMargin=28, rightMargin=28, topMargin=28, bottomMargin=28)
    story = [Paragraph("HeronIDP Local Folder Audit – Summary", styles["Title"])]
    meta = [[Paragraph(f"<b>{k}</b>", styles["BodyText"]), Paragraph(str(v), styles["BodyText"])] for k, v in _header(job)]
    story += [Table(meta, colWidths=[160, 620]), Spacer(1, 10)]
    stat_rows = [["Statistic", "Value"]] + [[k.replace("_", " ").capitalize(), str(v)] for k, v in stats.items()]
    t = Table(stat_rows, colWidths=[260, 120])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#303f1f")),
                           ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("GRID", (0, 0), (-1, -1), 0.25, colors.grey)]))
    story += [t, Spacer(1, 10), Paragraph("Findings and recommendations", styles["Heading2"])]
    findings = [r for r in rows if r["Audit Status"] != "Passed"]
    if not findings:
        story.append(Paragraph("No document findings. All scanned documents passed the checks.", styles["BodyText"]))
    for r in findings[:300]:
        story.append(Paragraph(
            f"<b>{r['File Name']}</b> – {r['Audit Status']} – {r['Finding Category']}: {r['Remarks']}",
            styles["BodyText"]))
    story += [Spacer(1, 8), Paragraph(
        "Recommendation: review items marked Review Required and Failed. Technical failures should be "
        "retried with the Retry Failed action before a finding is raised. Source files were not modified.",
        styles["BodyText"])]
    doc.build(story)
    return out.getvalue()
