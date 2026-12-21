"""Tests the repaired cross-document function from the patched app.py without Streamlit."""

import ast
import re
import unicodedata
from pathlib import Path

import pandas as pd

import os


def _find_app():
    """App file: HERON_APP_FILE, else the first of these next to this test."""
    configured = os.environ.get("HERON_APP_FILE")
    if configured:
        return Path(configured)
    here = Path(__file__).resolve().parent.parent
    for name in ("app_v3_themed.py", "app.py", "app_patched.py"):
        if (here / name).is_file():
            return here / name
    raise FileNotFoundError(
        "Set HERON_APP_FILE to the path of your app file (for example app_v3_themed.py)."
    )


EXTRACTION = Path(__file__).resolve().parent.parent / "src" / "documents" / "extraction.py"
SOURCES = [_find_app().read_text(encoding="utf-8"), EXTRACTION.read_text(encoding="utf-8")]
WANTED = {
    "_CORE_FIELDS",
    "_CORE_FIELD_ALIASES",
    "_CORE_ALIAS_LOOKUP",
    "_CORE_TOLERANCE",
    "canonical_field_of",
    "_core_clean",
    "_parse_money",
    "_parse_rate",
    "_parse_tenure_months",
    "_canon_name",
    "_core_canonical",
    "_format_core",
    "_rule_id",
    "_FIELD_DOCUMENT_TYPES",
    "_FINDING_COLUMNS",
    "_page_text",
    "compute_cross_document_findings",
}
ns = {"re": re, "pd": pd, "unicodedata": unicodedata, "hashlib": __import__("hashlib")}
for source in SOURCES:
    for node in ast.parse(source).body:
        name = getattr(node, "name", None)
        if name is None and isinstance(node, ast.Assign):
            name = getattr(node.targets[0], "id", None)
        if name in WANTED:
            exec(compile(ast.Module([node], []), "app", "exec"), ns)
compute = ns["compute_cross_document_findings"]


def rows(doc, **vals):
    return [
        {"Document": doc, "Field": f, "Value": v, "Page": "1", "Confidence": 0.9}
        for f, v in vals.items()
    ]


SCAN = pd.DataFrame(
    [
        {
            "Document": "sanction.pdf",
            "Document type": "Sanction Letter",
            "Scan status": "Scanned",
        },
        {
            "Document": "agreement.pdf",
            "Document type": "Legal / Agreement",
            "Scan status": "Scanned",
        },
    ]
)


def result(findings, field):
    return list(findings[findings["Field"] == field]["Result"])


def test_no_extraction_returns_not_run():
    out = compute(None, None)
    assert list(out["Result"]) == ["Not run"]


def test_consistent_and_mismatch_detected():
    ext = pd.DataFrame(
        rows("sanction.pdf", **{"Loan amount": "INR 50,00,000", "EMI": "INR 41,000"})
        + rows("agreement.pdf", **{"Loan amount": "INR 50,00,000", "EMI": "INR 45,000"})
    )
    out = compute(ext, SCAN)
    assert "Consistent in available evidence" in result(out, "Loan amount")
    assert "Potential mismatch" in result(out, "EMI")
    assert (out[out["Result"] == "Potential mismatch"]["Severity"] == "Major").all()


def test_emi_rounding_tolerance():
    ext = pd.DataFrame(
        rows("sanction.pdf", EMI="INR 41,000.40")
        + rows("agreement.pdf", EMI="INR 41,000")
    )
    assert "Consistent in available evidence" in result(compute(ext, SCAN), "EMI")


def test_missing_extraction_is_not_a_mismatch():
    ext = pd.DataFrame(rows("sanction.pdf", **{"Loan amount": "INR 50,00,000"}))
    out = compute(ext, SCAN)
    assert "Potential mismatch" not in set(out["Result"])
    assert "Insufficient evidence" in result(out, "Loan amount")
    assert "Field not extracted in document" in result(out, "Loan amount")


def test_scan_quality_finding_and_unique_rules():
    scan = SCAN.copy()
    scan.loc[0, "Scan status"] = "Needs review - OCR failed"
    ext = pd.DataFrame(rows("sanction.pdf", **{"Loan amount": "INR 1,00,000"}))
    out = compute(ext, scan)
    assert "Needs manual review" in set(out["Result"])
    assert out["Rule"].is_unique
