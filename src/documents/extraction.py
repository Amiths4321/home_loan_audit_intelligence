"""Document extraction shared by the dashboard and the API/worker pipeline.

Moved verbatim from app_v3_themed.py so both paths use one implementation.
Behaviour is unchanged. The comparison that motivated this is in docs/ocr_comparison/RESULTS.md.
"""
from __future__ import annotations

import logging

import heron_hardening as hh

logger = logging.getLogger("heronidp.extraction")


from collections import Counter

from io import BytesIO

from pathlib import Path

import heron_pg

import json

import os

import pandas as pd

import re

import shutil

import tempfile

import unicodedata

MAX_PDF_PAGES = 100

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp"}

DEFAULT_TESSERACT_PATHS = (
    Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe"),
    Path(r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe"),
    Path(r"C:\Tesseract-OCR\tesseract.exe"),
)

DOCUMENT_KEYWORDS = {
    "KYC / Identity": [
        "kyc",
        "identity proof",
        "pan card",
        "aadhaar",
        "passport",
        "voter id",
        "driving licence",
        "driving license",
    ],
    "Security / Hypothecation": [
        "hypothecation deed",
        "deed of hypothecation",
        "hypothecates",
        "first charge",
        "hypothecation",
        "hypothecated",
    ],
    "Loan Application": [
        "loan application",
        "application form",
        "loan applicant",
        "borrower",
    ],
    "Income / Salary Proof": [
        "salary slip",
        "payslip",
        "form 16",
        "income proof",
        "income tax return",
        "itr",
    ],
    "Bank Statement": [
        "bank statement",
        "account statement",
        "transaction history",
        "opening balance",
        "closing balance",
    ],
    "Consent / Fee Receipt": [
        "consent",
        "processing fee",
        "fee receipt",
        "utr",
        "neft",
    ],
    "Disbursement Advice": [
        "disbursement",
        "approval note",
        "disbursement advice",
        "rtgs",
        "nach",
    ],
    "Repayment / Servicing": [
        "repayment schedule",
        "installment",
        "instalment",
        "amortization",
        "emi",
    ],
    "Sanction Letter": [
        "sanction letter",
        "loan sanctioned",
        "sanctioned amount",
        "terms and conditions of sanction",
    ],
    "Property / Collateral": [
        "sale deed",
        "title deed",
        "property valuation",
        "encumbrance certificate",
        "collateral",
        "property document",
    ],
    "Credit Report": ["credit report", "cibil", "credit score"],
    "Legal / Agreement": [
        "loan agreement",
        "loan agrement",
        "mortgage deed",
        "legal opinion",
        "title search",
    ],
}

TITLE_RULES = [
    ("hypothecation deed", "Security / Hypothecation"),
    ("deed of hypothecation", "Security / Hypothecation"),
    ("sanction letter", "Sanction Letter"),
    ("mortgage deed", "Legal / Agreement"),
    ("loan agreement", "Legal / Agreement"),
    ("repayment schedule", "Repayment / Servicing"),
    ("amortization schedule", "Repayment / Servicing"),
    ("amortisation schedule", "Repayment / Servicing"),
    ("emi schedule", "Repayment / Servicing"),
]

AGREEMENT_FIELDS = [
    ("Agreement place and date", r"THIS AGREEMENT made at (.{3,80}?\b(?:19|20)\d{2})"),
    ("Borrower", r"(?-i:BETWEEN\s+([A-Z][A-Z0-9&.,'() -]{3,100}?)), a company\b"),
    ("Lender", r"(?-i:\bAND\s+([A-Z][A-Z&.'() -]{3,100}?)), a body corporate"),
    (
        "Borrower company ID (CIN)",
        r"Company Identification No\.?\s*([LU]\d{5}[A-Z]{2}\d{4}[A-Z]{3}\d{6})",
    ),
    (
        "Loan amount",
        r"term loan of\s*((?:\u20b9|Rs\.?|INR)\s*[\d,]+(?:/-)?(?:\s*\([^)]{5,150}\))?)",
    ),
    (
        "Total loan (all lenders)",
        r"Total Loan\W{0,3}\s*shall mean.{0,80}?((?:\u20b9|Rs\.?|INR)\s*[\d,]+(?:/-)?(?:\s*\([^)]{5,150}\))?)",
    ),
    ("Interest spread", r"(Spread of \d+ basis points above the .{3,40}?Base Rate)"),
    ("Base rate stated", r"present .{0,30}?Base Rate is\s*(\d+(?:\.\d+)?\s*%)"),
    (
        "Liquidated damages",
        r"liquidated damages at the rate of\s*(\d+(?:\.\d+)?\s*%.{0,40}?per annum)",
    ),
    (
        "Repayment terms",
        r"repay the principal amount of the Loan in (.{10,220}?)\s*as under",
    ),
    ("Guarantors", r"guarantees to be provided by the (.{10,400}?);?\s*\(ii\)"),
    (
        "Board resolution date",
        r"Resolution of its Board of Directors passed in that behalf on the (.{5,40}?\b(?:19|20)\d{2})",
    ),
    (
        "Borrower seal witness (named in text)",
        r"affixed in the presence of\s+((?:Shri|Smt|Mr|Mrs|Ms)\b\.?\s*.{3,120}?(?:Holder|Signatory|Director|Secretary))(?=\s*\.(?:\s|$))",
    ),
    (
        "Lender signatory (named in text)",
        r"SIGNED AND DELIVERED.{0,80}?hand of\s+((?:Shri|Smt|Mr|Mrs|Ms)\b\.?\s*.{3,60}?)\s+an? authori[sz]ed",
    ),
]

HYPOTHECATION_FIELDS = [
    ("Deed place", r"executed at\s+([A-Za-z][A-Za-z ]{2,30}?)\s+on\b"),
    (
        "Deed date",
        r"executed at\s+[A-Za-z][A-Za-z ]{2,30}?\s+on\s*"
        r"(\d{1,2}\s*[./-]\s*\d{1,2}\s*[./-]\s*(?:19|20)\d{2})",
    ),
    ("Borrower", r"\bby\s+M/s\.?\s+(.{3,80}?)\s+(?:incorporated|a company)\b"),
    (
        "Borrower registered office",
        r"registered office at\s+(.{10,160}?)\s+through its",
    ),
    (
        "Authorised signatory (named in text)",
        r"authori[sz]ed\s+signator(?:y|ies)\s+(.{3,60}?)\s*\(hereinafter",
    ),
    ("Bank (in favour of)", r"IN FAVOU?R OF\s+(.{3,60}?\b(?:LTD|LIMITED)\b)"),
    ("Facility type", r"credit facility in the form of\s+(.{3,60}?)\s+aggregating"),
    (
        "Facility amount",
        r"aggregating\s+to\s*((?:\u20b9|Rs\.?|INR)\s*[\d,]+(?:\.\d+)?(?:/-)?"
        r"(?:\s*\([^)]{5,100}\))?)",
    ),
    ("Sanction letter number", r"sanction letter no\.?\s*([A-Z0-9][A-Z0-9/._-]{5,40})"),
    (
        "Sanction letter date",
        r"sanction letter no\.?\s*[A-Z0-9][A-Z0-9/._-]{5,40}\s*dated\s*"
        r"(\d{1,2}\s*[./-]\s*\d{1,2}\s*[./-]\s*(?:19|20)\d{2})",
    ),
    (
        "Type of charge",
        r"hypothecates\s+by\s+way\s+of\s+((?:first|second|pari passu)\s+charge)",
    ),
]

STAMP_PATTERN = r"INDIA NON[ -]?JUDICIAL|\be-Stamp\b"

STAMP_FIELDS = [
    ("Stamp certificate number", r"\b(IN-[A-Z]{2}\d{10,20}[A-Z])\b"),
    (
        "Stamp issue date",
        r"Issued Date\W{0,12}(\d{1,2}-[A-Za-z]{3}-\d{4}(?: \d{1,2}:\d{2} [AP]M)?)",
    ),
    ("Unique document reference", r"\b(SUBIN-[A-Z0-9]{15,45})\b"),
    ("Stamp purchased by", r"Purchased by\W{0,12}(.{3,80}?\b(?:LTD|LIMITED)\b)"),
    ("Stamp duty amount (Rs.)", r"Stamp Duty Amount\s*\([^)]{1,8}\)\D{0,12}([\d,]+)"),
    (
        "Linked agreement date",
        r"PART OF .{0,30}?AGREEMENT\W{0,12}DATED (\d{1,2}[./-]\d{1,2}[./-]\d{4})",
    ),
    ("In favour of", r"IN FAVOU?R OF ([A-Z&' -]{3,80}?)\s*(?:[.,;]|$)"),
]

EXECUTION_PATTERN = (
    r"IN WITNESS WHEREOF|SIGNED AND DELIVERED|COMMON SEAL OF|Authori[sz]ed Signatory"
)

_NAME_STOP = (
    "Co|Borrower|Borrowers|Applicant|Application|Joint|Jointly|Loan|Sanction|Sanctioned|Amount|Interest|Rate|"
    "Tenure|Tenor|EMI|Monthly|Date|Property|Address|Signature|Primary|Name|Customer|Branch|"
    "Lender|Bank|Reference|Account|Facility|Type|Purpose|Mobile|Email|Repayment|Processing|"
    "Rupees|The|This|That|Shall|Agrees|Details|Particulars|Information|Declaration|And|Or|Of|"
    "For|Dated|Place|Schedule|Number|No|Mr|Mrs|Ms|Shri|Smt|Dr|Residential|Permanent|Current|"
    "Office|Occupation|Employer|Income|Age|Gender|Status|Relationship|Share|Ownership|Parties|Party|"
    "Opening|Closing|Annual|Calculated|First|Illustrative|Total|Principal|Instalment|Installment|"
    "Balance|Summary|Value|Role|Capacity|Field|Page|Document|Disbursement|Mandate|Valuation|Schedule"
)

_TOK = rf"(?:(?!(?:{_NAME_STOP})\b)(?:[A-Z][a-z]+(?:['\-][A-Z][a-z]+)?|[A-Z]\.))"

_NAME = rf"(?:(?:Mr|Mrs|Ms|Shri|Smt|Dr)\.?\s+)?{_TOK}(?:\s+{_TOK}){{1,2}}"

_LB = r"(?<![A-Za-z\-])(?<![Cc]o )"

_BORROWER_PATTERNS = [
    rf"(?i)(?<![A-Za-z])Borrower\s+({_NAME})\s+Primary\s+borrower\b",
    rf"{_LB}(?i:primary\s+borrower(?:\s+name)?|borrower\s+name|name\s+of\s+(?:the\s+)?borrower|applicant\s+name|name\s+of\s+(?:the\s+)?applicant)\s*[:\-]?\s*({_NAME})",
    rf"({_NAME})\s*\(\s*(?i:primary(?:\s+borrower)?)\s*\)",
    rf"(?i:first\s*/\s*second\s+parties?)\s+({_NAME})\s*/\s*{_NAME}",
    rf"(?i:borrower\s*/\s*co-?\s*borrower)\s*[:\-]?\s*({_NAME})\s*/\s*{_NAME}",
    rf"{_LB}(?i:borrowers?|applicant)\s*[:\-]\s*({_NAME})",
]

_COBORROWER_PATTERNS = [
    rf"(?i)(?<![A-Za-z])Co-borrower\s+({_NAME})\s+Joint\s+borrower\b",
    rf"(?i:borrower\s*/\s*co-?\s*borrower)\s*[:\-]?\s*{_NAME}\s*/\s*({_NAME})",
    rf"(?i:first\s*/\s*second\s+parties?)\s+{_NAME}\s*/\s*({_NAME})",
    rf"({_NAME})\s*\(\s*(?i:co-?\s*borrower)\s*\)",
    rf"(?<!/ )(?<!/)(?<![A-Za-z])(?i:co-?\s*borrower(?:\s+name)?|co-?\s*applicant(?:\s+name)?|name\s+of\s+(?:the\s+)?co-?\s*borrower)(?:\s*\([^)]{{0,25}}\))?\s*[:\-]?\s*({_NAME})",
]

_SEP = r"(?:\s*(?:approximately|approx\.?|about|of|is|[:\-=]))*\s*"

_AMT = r"((?:INR|Rs\.?|₹)?\s*\d[\d,]*(?:\.\d{1,2})?(?:\s*(?:lakhs?|lacs?|crores?|million))?)"

_AMOUNT_PATTERNS = [
    rf"(?<![a-z])(?:sanctioned\s+loan\s+amount|sanctioned\s+amount|loan\s+amount\s+sanctioned|amount\s+sanctioned|loan\s+amount|facility\s+amount|amount\s+of\s+loan|principal\s+amount|loan\s+principal|opening\s+principal|term\s+loan\s+of)(?:\s*\(\s*(?:INR|Rs\.?|₹)\s*\))?{_SEP}{_AMT}",
]

_RATE_VAL = r"(\d{1,2}(?:\.\d{1,3})?\s*%(?:\s*(?:p\.?\s?a\.?|per\s+annum))?(?:\s*,?\s*(?:floating|fixed|variable))?)"

_RATE_PATTERNS = [
    rf"(?<![a-z])(?<!penal )(?<!default )(?<!overdue )(?<!additional )(?:effective\s+rate\s+of\s+interest|rate\s+of\s+interest|interest\s+rate|roi)(?:\s*(?:/\s*roi\b|\([^)]{{1,30}}\)))*(?:\s+per\s+annum)?{_SEP}{_RATE_VAL}",
]

_TEN_VAL = r"(\d{1,3}(?:\.\d+)?\s*(?:years?|yrs?|months?|mths?)(?:\s*\(\s*(?:approx\.?\s*)?\d{1,3}(?:\.\d+)?\s*(?:years?|yrs?|months?)\s*\))?(?:\s*(?:and\s+)?\d{1,2}\s*months?)?)"

_TENURE_PATTERNS = [
    rf"(?<![a-z])(?:loan\s+tenure|tenure|tenor|repayment\s+period|loan\s+term|term\s+of\s+(?:the\s+)?loan)(?:\s*/\s*instal?lments?)?(?:\s*\([^)]{{1,25}}\))?{_SEP}{_TEN_VAL}",
    (
        r"(?<![a-z])(?:loan\s+tenure|tenure|tenor|loan\s+term)\s*\(\s*(months?|years?)\s*\)\s*[:\-]?\s*(\d{1,3}(?:\.\d+)?)\b",
        lambda m: f"{m.group(2)} {m.group(1).lower()}",
    ),
]

_EMI_LABEL = (
    r"(?<![a-z])(?:(?:(?:indicative|approximate|approx\.?|estimated)\s+)?(?:monthly|equated\s+monthly)\s+instal?lments?"
    r"|(?:(?:indicative|approximate|approx\.?|estimated)\s+)?(?:monthly\s+)?emi)(?:\s+amount)?"
    r"(?!\s*(?:start|due|date|commence|day|bounce|moratorium|holiday|dishonou?r|charges?))"
    r"(?:\s*/\s*cycle)?(?:\s*\([^)]{1,30}\))?"
)

_EMI_PATTERNS = [
    rf"{_EMI_LABEL}{_SEP}((?:INR|Rs\.?|₹)\s*\d[\d,]*(?:\.\d{{1,2}})?)",
    (
        rf"{_EMI_LABEL}\s*\(\s*(?:INR|Rs\.?|₹)\s*\)\s*[:\-]?\s*(\d[\d,]*(?:\.\d{{1,2}})?)",
        lambda m: "INR " + m.group(1),
    ),
]

_BORROWER_LABEL = (
    r"(?:applicant\s*/\s*primary\s+borrower|borrower\s*/\s*applicant|primary\s+borrower(?:\s+name)?"
    r"|primary\s+applicant|borrower(?:\s+name)?|name\s+of\s+(?:the\s+)?borrower"
    r"|applicant(?:\s+name)?|name\s+of\s+(?:the\s+)?applicant)"
)

_COBORROWER_LABEL = (
    r"(?:co-?\s*borrower(?:\s+name)?|co-?\s*applicant(?:\s+name)?|joint\s+borrower"
    r"|name\s+of\s+(?:the\s+)?co-?\s*borrower)"
)

_NAME_TAIL_CUT = re.compile(r"\s*(?:[,;(]|\s(?:s/o|d/o|w/o|c/o|aged|age)\b).*$", re.I)

_CELL_SPLIT = re.compile(r"\s{2,}|\t|\s*\|\s*")

_ROLE_BORROWER = re.compile(rf"(?i)^{_BORROWER_LABEL}$")

_ROLE_COBORROWER = re.compile(rf"(?i)^{_COBORROWER_LABEL}$")

_CAPACITY = re.compile(r"(?i)^(?:(primary|sole|principal|main)|(joint|secondary))\s+(?:borrower|applicant)$")

COMMON_WORDS = set(
    [
        "the",
        "of",
        "and",
        "to",
        "in",
        "by",
        "for",
        "with",
        "from",
        "that",
        "this",
        "which",
        "shall",
        "may",
        "any",
        "all",
        "our",
        "bank",
        "loan",
        "borrower",
        "lender",
        "agreement",
        "deed",
        "company",
        "limited",
        "ltd",
        "private",
        "credit",
        "facility",
        "account",
        "amount",
        "sanction",
        "sanctioned",
        "letter",
        "date",
        "dated",
        "rupees",
        "only",
        "hereby",
        "hereinafter",
        "herein",
        "thereof",
        "whereas",
        "witness",
        "signed",
        "executed",
        "office",
        "registered",
        "under",
        "act",
        "pursuant",
        "terms",
        "conditions",
        "charge",
        "security",
        "stock",
        "goods",
        "assets",
        "present",
        "future",
        "time",
        "such",
        "not",
        "been",
        "has",
        "have",
        "its",
        "their",
        "they",
        "are",
        "was",
        "were",
        "will",
        "upon",
        "being",
        "between",
        "interest",
        "rate",
        "payment",
        "repay",
        "repayment",
        "principal",
        "guarantee",
        "guarantor",
        "director",
        "signatory",
        "authorised",
        "authorized",
        "behalf",
        "favour",
        "india",
        "branch",
        "address",
    ]
)

MIN_OCR_QUALITY = 0.12

OCR_ENGINE = os.environ.get("HERON_OCR_ENGINE", "tesseract").strip().lower()

_PADDLE_OCR_ENGINE = None

_PADDLE_OCR_INIT_ERROR = None

_PADDLE_OCR_RUNTIME_ERROR = (
    None  # cache incompatible-runtime failures to avoid retrying each page
)

_SCHEMA_READY = False

def _apply_line_aware_names(text, rows, source_label):
    """Replace the two name rows using line-aware candidates (see _line_aware_names)."""
    found, structured = _line_aware_names(text)
    by_field = {r["Field"]: r for r in rows}
    for field, cands in found.items():
        if not cands and not structured:
            # Text carries no line boundaries (flattened OCR): the broad pattern result
            # stays, but it can never be trusted without a human check.
            row = by_field.get(field)
            if row and row["Confidence"] > 0:
                row["Confidence"] = 0.70
                row["Review"] = "Extracted from text without line boundaries - human review required"
            continue
        distinct = sorted({c["value"].casefold() for c in cands})
        target = by_field.get(field)
        if target is None:
            continue
        if not cands:
            target.update(
                Value="Not found - review", Page=None, Confidence=0.0,
                Review="MISSING - check wording / OCR",
                Evidence="No unambiguous labelled name found on any single line or table row. "
                         "The field may be absent, worded differently, or missed by OCR; check the original page.",
                Method=f"Line-aware extraction ({source_label}); no evidence match")
        elif len(distinct) > 1:
            target.update(
                Value="Not found - review", Page=cands[0]["page"], Confidence=0.0,
                Review="AMBIGUOUS - conflicting candidates; human review required",
                Evidence="Candidates: " + "; ".join(f"{c['value']} (page {c['page']})" for c in cands),
                Method=f"Line-aware extraction ({source_label}); ambiguous")
        else:
            c = cands[0]
            target.update(
                Value=c["value"], Page=c["page"], Confidence=c["confidence"],
                Review=c["review"], Evidence=c["evidence"],
                Method=f"{c['method']} ({source_label})")
    return rows

def _capacity(cell):
    """'primary', 'joint' or None for a capacity cell."""
    m = _CAPACITY.match(" ".join(str(cell).split()))
    return None if not m else ("primary" if m.group(1) else "joint")

def _clean_evidence_snippet(text, start, end, max_chars=280):
    """Return a readable, word-boundary-safe evidence excerpt around a match."""
    if not text:
        return ""
    left = max(0, start - 105)
    right = min(len(text), max(end, start + 1) + 145)
    excerpt = re.sub(r"_{4,}", "[blank line]", text[left:right])
    excerpt = re.sub(r"\s+", " ", excerpt).strip()
    # Trim partial words at excerpt edges; preserve the matched phrase itself.
    if left > 0:
        cut = re.search(r"\s", excerpt)
        if cut and cut.start() < 24:
            excerpt = excerpt[cut.end() :]
    if right < len(text):
        cut = excerpt.rfind(" ")
        if cut > max_chars - 35:
            excerpt = excerpt[:cut]
    if len(excerpt) > max_chars:
        excerpt = excerpt[:max_chars]
        cut = excerpt.rfind(" ")
        if cut > max_chars - 45:
            excerpt = excerpt[:cut]
        excerpt = excerpt.rstrip(" ,;:-") + " …"
    return excerpt

def _configure_tesseract(pytesseract):
    executable = find_tesseract_executable()
    if not executable:
        raise FileNotFoundError(
            "Tesseract OCR engine was not found. Install it or set TESSERACT_CMD "
            "to the full path of tesseract.exe."
        )
    pytesseract.pytesseract.tesseract_cmd = executable

def _core_clean(value):
    """Return the value, or None when it is empty or an extraction-miss placeholder."""
    value = unicodedata.normalize(
        "NFKC", str(value if value is not None else "")
    ).strip()
    if not value or value.casefold() in {"nan", "none", "<na>", "n/a"}:
        return None
    if re.search(
        r"not found|not detected|missing|not extracted|no matching|review required|"
        r"not applicable|not evaluated|not separately",
        value,
        re.IGNORECASE,
    ):
        return None
    return value

def _evidence_for_extracted_rows(rows, pages, method="PDF text layer / OCR text"):
    """Attach readable evidence and transparent extraction-status metadata.

    Confidence is a heuristic for extraction evidence, not a calibrated probability
    that the value is legally correct. Review labels remain authoritative.
    """
    for row in rows:
        value = str(row.get("Value", "") or "")
        page_num = row.get("Page")
        page_text = ""
        if page_num:
            try:
                page_text = pages[int(str(page_num).split(",")[0]) - 1]
            except (ValueError, TypeError, IndexError):
                page_text = ""
        review = str(row.get("Review", ""))
        if (
            "not stated in this agreement" in value.lower()
            or "not separately stated" in review.lower()
        ):
            row["Evidence"] = (
                "No distinct aggregate amount for this field was located in the agreement text; the document does not separately state it."
            )
            row["Confidence"] = 0.78
            row["Method"] = "Negative evidence / field-presence check in extracted text"
            continue
        if "not found" in value.lower() or "missing" in review.lower():
            row["Evidence"] = (
                "No matching value was located in the extracted text for this field. This may mean the field is absent, uses different wording, or OCR/extraction missed it; check the source page."
            )
            row["Confidence"] = 0.0
            row["Method"] = method + "; no evidence match"
            continue
        if "not applicable" in value.lower() or "n/a" in review.lower():
            row.setdefault(
                "Evidence",
                "This field is not applicable to the detected individual-borrower document context; confirm the party type on the source page.",
            )
            row.setdefault("Confidence", 0.98)
            row.setdefault("Method", "Rule-based applicability classification")
            continue
        if "blank execution field" in value.lower():
            snippet_match = re.search(
                r".{0,90}Witness\s*[12]?\s*name/address/signature.{0,120}",
                page_text,
                re.IGNORECASE,
            )
            evidence = (
                _clean_evidence_snippet(
                    page_text, snippet_match.start(), snippet_match.end()
                )
                if snippet_match
                else "Witness name/address/signature field is present but blank."
            )
            row.setdefault("Evidence", evidence)
            row.setdefault("Confidence", 0.98)
            row.setdefault("Method", "Blank-field detection; manual execution review")
            continue
        evidence = ""
        if page_text and value:
            # Find every occurrence and prefer the one closest to a matching
            # field label (not a repeated stamp-name/footer occurrence).
            candidates = []
            search_text = page_text.casefold()
            needle = value.casefold()
            if needle:
                pos = 0
                while True:
                    idx = search_text.find(needle, pos)
                    if idx < 0:
                        break
                    context = page_text[
                        max(0, idx - 150) : min(
                            len(page_text), idx + min(len(value), 220) + 150
                        )
                    ]
                    candidates.append((idx, context))
                    pos = idx + max(1, len(needle))
            if not candidates:
                tokens = [t for t in re.findall(r"[A-Za-z0-9₹]+", value) if len(t) >= 4]
                for token in tokens[:3]:
                    pos = 0
                    while True:
                        idx = search_text.find(token.casefold(), pos)
                        if idx < 0:
                            break
                        context = page_text[
                            max(0, idx - 150) : min(
                                len(page_text), idx + len(token) + 150
                            )
                        ]
                        candidates.append((idx, context))
                        pos = idx + len(token)
                    if candidates:
                        break
            field_name = str(row.get("Field", "")).casefold()
            label_terms = {
                "borrower": [
                    "borrowers",
                    "primary borrower",
                    "borrower:",
                    "borrower particulars",
                ],
                "co-borrower": ["co-borrower", "co borrower"],
                "lender": ["registered name", "lender particulars", "lender"],
                "loan amount": [
                    "sanctioned amount",
                    "loan amount",
                    "sanctioned loan amount",
                ],
                "interest spread": ["benchmark", "spread", "interest structure"],
                "base rate": ["benchmark", "repo rate", "base rate"],
                "emi": [
                    "emi",
                    "monthly installment",
                    "monthly instalment",
                    "emi / cycle",
                ],
                "tenure": ["tenure", "repayment period", "installments"],
                "witness": ["witness", "witness 1", "witness 2"],
                "signatory": [
                    "lender signatory",
                    "authorized signatory",
                    "authorised signatory",
                ],
                "property": [
                    "full address",
                    "property address",
                    "property description",
                ],
                "mandate": ["maximum debit limit", "mandate"],
                "agreement": [
                    "agreement / loan account",
                    "execution date / place",
                    "execution date",
                ],
                "repayment": [
                    "tenure / installments",
                    "emi / cycle",
                    "repayment terms",
                ],
                "penal": [
                    "late installment charge",
                    "penal charges",
                    "liquidated damages",
                ],
                "cts": ["cts / survey", "survey"],
            }
            terms = []
            for key, vals in label_terms.items():
                if key in field_name:
                    terms.extend(vals)

            def evidence_score(candidate):
                context = candidate[1].casefold()
                score = sum(2 for term in terms if term in context)
                if (
                    "home loan: borrower" in field_name
                    and "co-borrower" not in field_name
                    and "co-borrower" in context
                ):
                    score -= 2
                if "home loan: co-borrower" in field_name and "co-borrower" in context:
                    score += 4
                if "stamp names" in context and "borrower" in field_name:
                    score -= 1
                return score

            if candidates:
                idx, context = max(candidates, key=evidence_score)
                # Context may be a long table row or sentence; normalize and cap
                # without clipping in the middle of a word.
                local_end = idx + min(len(value), 220)
                evidence = _clean_evidence_snippet(page_text, idx, local_end)
        row.setdefault(
            "Evidence",
            evidence
            if evidence
            else "The field value was extracted by a pattern, but an exact source passage could not be matched. Verify the value on the cited page.",
        )
        if "VERIFY" in review.upper() or "EXTRACTED" in review.upper():
            row.setdefault("Confidence", 0.86)
        else:
            row.setdefault("Confidence", 0.72)
        row.setdefault("Method", method)
    return rows

def _first_valid_match(text, patterns, validator, flags):
    for spec in patterns:
        regex, builder = spec if isinstance(spec, tuple) else (spec, None)
        for m in re.finditer(regex, text, flags):
            value = builder(m) if builder else m.group(1)
            value = re.sub(r"\s+", " ", value).strip(" :;,.-")
            if validator(value):
                return value, m
    return None, None

def _get_paddle_ocr_engine():
    """Initialize PaddleOCR once per Streamlit process (model loading is expensive)."""
    global _PADDLE_OCR_ENGINE, _PADDLE_OCR_INIT_ERROR
    if _PADDLE_OCR_ENGINE is not None:
        return _PADDLE_OCR_ENGINE
    if _PADDLE_OCR_INIT_ERROR:
        raise RuntimeError(_PADDLE_OCR_INIT_ERROR)
    try:
        from paddleocr import PaddleOCR

        # PaddleOCR 2.x parameters; fall back to the smaller common constructor
        # accepted by PaddleOCR 3.x.
        try:
            engine = PaddleOCR(use_angle_cls=True, lang="en", show_log=False)
        except (TypeError, ValueError):
            try:
                engine = PaddleOCR(lang="en", use_textline_orientation=True)
            except (TypeError, ValueError):
                engine = PaddleOCR(lang="en")
        _PADDLE_OCR_ENGINE = engine
        return engine
    except Exception as exc:
        _PADDLE_OCR_INIT_ERROR = str(exc)
        raise

def _join_pages(pages):
    """Return (full_text, page_of) where page_of maps a position to a page number."""
    full_text = ""
    page_starts = []
    for page in pages:
        page_starts.append(len(full_text))
        full_text += page + " "

    def page_of(position):
        return sum(1 for start in page_starts if start <= position)

    return full_text, page_of

def _line_aware_names(text):
    """Return ({field: [candidate, ...]}, has_line_structure).

    A candidate is dict(value, page, evidence, method, confidence, review)."""
    found = {"Borrower name": [], "Co-borrower name": []}
    pages = [
        # keep runs of 2+ spaces / tabs (column gaps) as a double space; collapse the rest
        [ln for ln in (re.sub(r"[ \t\u00a0]{2,}|\t", "  ", unicodedata.normalize("NFKC", raw).strip())
                       for raw in page.splitlines()) if ln]
        for page in (text or "").split("\f")
    ]
    structured = any(len(lines) >= 3 for lines in pages)

    def add(field, value, page_no, evidence, method, conf, review):
        found[field].append(dict(value=value, page=page_no, evidence=evidence,
                                 method=method, confidence=conf, review=review))

    ok = "Extracted - verify against source page"
    for page_no, lines in enumerate(pages, start=1):
        i = 0
        while i < len(lines):
            line = re.sub(r"[\u2010-\u2015\u2212]", "-", lines[i])
            # 1) table rows: Role | Name | Capacity, one cell per line ...
            role = line
            if (i + 1 < len(lines)
                    and (_ROLE_BORROWER.match(role) or _ROLE_COBORROWER.match(role))
                    and not re.search(r":\s*\S", role)):
                name = _name_from_cell(lines[i + 1])
                cap = lines[i + 2] if i + 2 < len(lines) else ""
                is_co = bool(_ROLE_COBORROWER.match(role))
                if name:
                    got = _capacity(cap)
                    cap_ok = got == ("joint" if is_co else "primary")
                    if got and not cap_ok:
                        pass  # role and capacity contradict each other: unsupported
                    else:
                        used = [role, lines[i + 1]] + ([cap] if cap_ok else [])
                        add("Co-borrower name" if is_co else "Borrower name", name, page_no,
                            " | ".join(used), "Line-aware table extraction (Role/Name/Capacity)",
                            0.90, ok)
                        i += 3 if cap_ok else 2
                        continue
            # 2) table rows or labelled pairs on one line: "Borrower  Name  Capacity",
            #    "Borrower: A | Co-borrower: B"
            for seg in _CELL_SPLIT.split(line):
                seg = seg.strip()
                m = re.match(rf"(?i)^({_COBORROWER_LABEL}|{_BORROWER_LABEL})\s*[:\-]\s*(.+)$", seg)
                if m:
                    name = _name_from_cell(m.group(2))
                    if name:
                        is_co = bool(_ROLE_COBORROWER.match(m.group(1).strip()))
                        add("Co-borrower name" if is_co else "Borrower name", name, page_no,
                            seg, "Line-aware labelled extraction", 0.90, ok)
            cells = [c.strip() for c in _CELL_SPLIT.split(line) if c.strip()]
            if len(cells) >= 2 and (_ROLE_BORROWER.match(cells[0]) or _ROLE_COBORROWER.match(cells[0])):
                name = _name_from_cell(cells[1])
                cap = cells[2] if len(cells) > 2 else ""
                is_co = bool(_ROLE_COBORROWER.match(cells[0]))
                got = _capacity(cap)
                cap_bad = bool(got) and got != ("joint" if is_co else "primary")
                if name and not cap_bad:
                    add("Co-borrower name" if is_co else "Borrower name", name, page_no,
                        line, "Line-aware table-row extraction", 0.90, ok)
            # 3) label alone on a line, value alone on the next ("Borrower" / "Aarav Mehta")
            elif (i + 1 < len(lines) and (_ROLE_BORROWER.match(line.rstrip(":")) or _ROLE_COBORROWER.match(line.rstrip(":")))):
                pass  # covered by the table-cell rule above
            i += 1
    return found, structured

def _merge_core_rows(existing, core_rows):
    """Add canonical rows without duplicating a row the older extractor already produced."""
    plain = lambda v: (
        re.sub(r"\s+", " ", re.sub(r"\([^)]*\)", "", str(v))).strip().casefold()
    )
    merged = list(existing)
    by_field = {}
    for i, row in enumerate(merged):
        by_field.setdefault(row.get("Field"), []).append(i)
    for core in core_rows:
        idxs = by_field.get(core["Field"], [])
        if not idxs:
            merged.append(core)
            continue
        if _core_clean(core["Value"]) is None:
            continue
        found = [i for i in idxs if _core_clean(merged[i]["Value"]) is not None]
        if not found:
            merged[idxs[0]] = core
        elif all(plain(merged[i]["Value"]) != plain(core["Value"]) for i in found):
            merged.append(
                core
            )  # different value: keep both so the conflict stays visible
    return merged

def _name_from_cell(cell):
    """Return a validated person name from ONE cell/segment, else None."""
    cell = _NAME_TAIL_CUT.sub("", " ".join(str(cell).split())).strip(" :;-")
    return cell if cell and re.fullmatch(_NAME, cell) else None

def _normalise_pages(text):
    """One cleaned string per page (pages are separated by form feeds)."""
    return [
        " ".join(unicodedata.normalize("NFKC", page).split())
        for page in (text or "").split("\f")
    ]

def _ocr_scanned_page(page, pytesseract):
    """OCR one image-only page; try several page-segmentation modes, keep the best."""
    import fitz
    from PIL import Image, ImageOps

    language = os.environ.get("TESSERACT_LANG", "eng")
    # Render at 300 DPI for OCR. Upsampling cannot restore lost detail in a
    # low-resolution source scan, but it often improves OCR segmentation.
    pix = page.get_pixmap(matrix=fitz.Matrix(300 / 72, 300 / 72), alpha=False)
    gray = Image.open(BytesIO(pix.tobytes("png"))).convert("L")

    # Normalise width and contrast; retain grayscale for faint stamps and signatures.
    target = 3200
    if abs(gray.width - target) > 300:
        gray = gray.resize(
            (target, round(gray.height * target / gray.width)), Image.LANCZOS
        )
    gray = ImageOps.autocontrast(gray, cutoff=2)

    # Test both grayscale and a gentle thresholded version. Do not use aggressive
    # thresholding alone because it can erase faint printed text or stamp details.
    threshold = gray.point(lambda px: 255 if px > 178 else 0)
    best = ""
    for image_variant in (gray, threshold):
        for psm in (6, 4, 11, 3):
            text = pytesseract.image_to_string(
                image_variant, lang=language, config=f"--psm {psm}", timeout=60
            )
            score = (ocr_quality(text), count_real_words(text), len(text.strip()))
            best_tuple = (ocr_quality(best), count_real_words(best), len(best.strip()))
            if score > best_tuple:
                best = text
            if ocr_quality(best) >= MIN_OCR_QUALITY and count_real_words(best) >= 40:
                break
        if ocr_quality(best) >= MIN_OCR_QUALITY and count_real_words(best) >= 40:
            break
    return best

def _ocr_scanned_page_paddle(page):
    """OCR a scanned page with cached PaddleOCR (supports major API generations)."""
    global _PADDLE_OCR_RUNTIME_ERROR
    if _PADDLE_OCR_RUNTIME_ERROR:
        raise RuntimeError(
            f"PaddleOCR disabled after a runtime error: {_PADDLE_OCR_RUNTIME_ERROR}"
        )

    import fitz
    import numpy as np
    from PIL import Image

    engine = _get_paddle_ocr_engine()
    pix = page.get_pixmap(matrix=fitz.Matrix(300 / 72, 300 / 72), alpha=False)
    image = Image.open(BytesIO(pix.tobytes("png"))).convert("RGB")
    array = np.asarray(image)
    try:
        result = None
        if hasattr(engine, "predict"):
            result = engine.predict(array)
        elif hasattr(engine, "ocr"):
            try:
                result = engine.ocr(array, cls=True)
            except TypeError:
                result = engine.ocr(array)
        return _paddle_result_to_text(result)
    except Exception as exc:
        # Cache incompatible Paddle/PaddlePaddle runtime failures. The caller will
        # still attempt Tesseract for this page and subsequent pages.
        _PADDLE_OCR_RUNTIME_ERROR = str(exc)[:500]
        raise

def _paddle_result_to_text(result):
    """Extract recognised strings from PaddleOCR 2.x and 3.x result objects."""
    lines = []

    def add_item(item):
        if isinstance(item, dict):
            for key in ("rec_texts", "texts", "text"):
                value = item.get(key)
                if isinstance(value, (list, tuple)):
                    lines.extend(str(x).strip() for x in value if str(x).strip())
                    return
                if isinstance(value, str) and value.strip():
                    lines.append(value.strip())
                    return
        # PaddleOCR 3.x may expose OCRResult-like objects with a json property.
        for attr in ("rec_texts", "texts"):
            value = getattr(item, attr, None)
            if isinstance(value, (list, tuple)):
                lines.extend(str(x).strip() for x in value if str(x).strip())
                return
        value = getattr(item, "json", None)
        if isinstance(value, dict):
            add_item(value)
            return
        if isinstance(value, str):
            try:
                add_item(json.loads(value))
                return
            except Exception:
                pass
        # PaddleOCR 2.x line shape: [box, (recognized_text, confidence)].
        try:
            text = item[1][0]
            if isinstance(text, str) and text.strip():
                lines.append(text.strip())
                return
        except (TypeError, IndexError, KeyError):
            pass

    if result is None:
        return ""
    if isinstance(result, dict) or hasattr(result, "json"):
        add_item(result)
    else:
        try:
            for item in result:
                if isinstance(item, (list, tuple)):
                    # 2.x returns a page list of line items; 3.x may return page results.
                    if item and isinstance(item[0], (list, tuple)):
                        for line in item:
                            add_item(line)
                    else:
                        add_item(item)
                else:
                    add_item(item)
        except TypeError:
            add_item(result)
    return "\n".join(lines)

def _parse_money(value):
    m = re.search(
        r"(\d[\d,]*(?:\.\d+)?)\s*(lakhs?|lacs?|crores?|million)?",
        str(value or ""),
        re.IGNORECASE,
    )
    if not m:
        return None
    try:
        number = float(m.group(1).replace(",", ""))
    except ValueError:
        return None
    unit = (m.group(2) or "").lower()
    if unit.startswith(("lakh", "lac")):
        number *= 100_000
    elif unit.startswith("crore"):
        number *= 10_000_000
    elif unit == "million":
        number *= 1_000_000
    return round(number, 2) if number > 0 else None

def _parse_rate(value):
    """Percentage only. Requires a % sign, so money can never be read as a rate."""
    text = str(value or "")
    m = re.search(
        r"=\s*(?:roi\s*)?(\d{1,2}(?:\.\d+)?)\s*%", text, re.IGNORECASE
    ) or re.search(r"(\d{1,2}(?:\.\d+)?)\s*%", text)
    if not m:
        return None
    rate = float(m.group(1))
    return round(rate, 4) if 0 < rate <= 40 else None

def _parse_tenure_months(value):
    """Normalise any tenure wording to months."""
    text = str(value or "").lower()
    years = re.search(r"(\d+(?:\.\d+)?)\s*(?:years?|yrs?)\b", text)
    months = re.search(r"(\d+(?:\.\d+)?)\s*(?:months?|mths?)\b", text)
    if years and months:
        y, mo = float(years.group(1)), float(months.group(1))
        total = (
            mo if abs(mo - y * 12) < 0.01 else y * 12 + mo
        )  # "240 months (20 years)"
    elif months:
        total = float(months.group(1))
    elif years:
        total = float(years.group(1)) * 12
    else:
        return None
    return round(total, 4) if total > 0 else None

def _production_runtime() -> bool:
    from config.settings import get_settings

    return get_settings().environment == "production"

def _stamp_ocr_variants(page):
    """OCR a scanned stamp page two more ways and return both texts."""
    import fitz
    import pytesseract
    from PIL import Image, ImageOps

    _configure_tesseract(pytesseract)
    # Prefer the original scanned picture: re-rendering it loses OCR detail.
    gray = None
    images = page.get_image_info(xrefs=True)
    if len(images) == 1 and images[0]["xref"] and page.rotation == 0:
        a, b, c, d = images[0]["transform"][:4]
        if a > 0 and d > 0 and abs(b) < 0.01 and abs(c) < 0.01:  # upright
            original = page.parent.extract_image(images[0]["xref"])["image"]
            picture = Image.open(BytesIO(original))
            if 500 <= picture.width <= 2600:
                gray = picture.convert("L")
    if gray is None:
        pix = page.get_pixmap(matrix=fitz.Matrix(150 / 72, 150 / 72), alpha=False)
        gray = Image.open(BytesIO(pix.tobytes("png"))).convert("L")

    def prepare(scale, contrast, target_width):
        # Cap very large scans so each read stays within memory and time limits.
        scale = min(scale, target_width / gray.width)
        image = gray.resize(
            (round(gray.width * scale), round(gray.height * scale)), Image.LANCZOS
        )
        # Trim the decorative side borders of the stamp paper.
        image = image.crop(
            (int(image.width * 0.09), 0, int(image.width * 0.90), image.height)
        )
        return ImageOps.autocontrast(image, cutoff=2) if contrast else image

    language = os.environ.get("TESSERACT_LANG", "eng")
    base = prepare(4, False, 3400)
    enhanced = prepare(3, True, 2600)
    # Add alternate segmentation and thresholded reads. These are still OCR
    # guesses from one source image, so agreement never replaces visual review.
    thresholded = ImageOps.autocontrast(gray, cutoff=1).resize(
        (min(3200, gray.width * 3), round(gray.height * min(3, 3200 / gray.width))),
        Image.LANCZOS,
    )
    thresholded = thresholded.point(lambda px: 255 if px > 165 else 0)
    return [
        pytesseract.image_to_string(base, lang=language, config="--psm 6", timeout=45),
        pytesseract.image_to_string(
            enhanced, lang=language, config="--psm 11", timeout=45
        ),
        pytesseract.image_to_string(
            thresholded, lang=language, config="--psm 6", timeout=45
        ),
        pytesseract.image_to_string(
            thresholded, lang=language, config="--psm 11", timeout=45
        ),
    ]

def _workflow_db():
    """Return an open PostgreSQL connection; schema is created once per process."""
    global _SCHEMA_READY
    conn = heron_pg.connect(_workflow_db_url())
    if _SCHEMA_READY:
        return conn
    try:
        if _production_runtime():
            # Production never runs DDL: `alembic upgrade head` owns the schema.
            heron_pg.require_schema(conn)
        else:
            try:
                # Already migrated (e.g. runtime role without DDL rights): nothing to do.
                heron_pg.require_schema(conn)
            except RuntimeError:
                heron_pg.apply_schema(conn)
    except Exception:
        conn.rollback()
        conn.close()
        raise
    _SCHEMA_READY = True
    return conn

def _workflow_db_url() -> str:
    """Return a PostgreSQL URL compatible with psycopg 3."""
    from config.settings import get_settings

    url = get_settings().database_url.strip()

    if url.startswith("postgresql+psycopg://"):
        url = url.replace("postgresql+psycopg://", "postgresql://", 1)

    if not url.startswith("postgresql://"):
        raise RuntimeError("HeronIDP requires PostgreSQL for workflow persistence.")

    return url

def check_signatures(content, text):
    """Classify signature-related evidence without asserting authenticity.

    Detects cryptographic signature fields, page images, vector drawing marks,
    PDF Ink/Stamp annotations, printed execution wording and blank signature
    fields. Vector/image evidence can be logos, lines or specimen marks, so it
    always requires human inspection.
    """
    pages = _normalise_pages(text)
    execution_pages = [
        number
        for number, page in enumerate(pages, 1)
        if re.search(EXECUTION_PATTERN, page, re.IGNORECASE)
        or re.search(
            r"borrower.{0,40}signature|co[- ]?borrower.{0,40}signature|witness.{0,50}signature|signature.{0,50}lender",
            page,
            re.IGNORECASE,
        )
    ]
    rows = [
        {
            "Field": "Execution / signature wording",
            "Value": "Found" if execution_pages else "Not found in extracted text",
            "Page": ", ".join(map(str, execution_pages)) or None,
            "Evidence": "; ".join(
                f"Page {n}: " + re.sub(r"\s+", " ", pages[n - 1])[:220]
                for n in execution_pages[:3]
            )
            or "No execution wording matched.",
            "Confidence": 0.96 if execution_pages else 0.0,
            "Method": "Text-pattern search in PDF text/OCR output",
        }
    ]

    try:
        import fitz

        pdf = fitz.open(stream=content, filetype="pdf")
        signed_fields = []
        unsigned_sig_fields = []
        for widget_page in pdf:
            for widget in widget_page.widgets() or []:
                if widget.field_type != fitz.PDF_WIDGET_TYPE_SIGNATURE:
                    continue
                name = widget.field_name or f"signature_{widget.xref}"
                # A signature field carries /V only after it has been signed.
                has_value = pdf.xref_get_key(widget.xref, "V")[0] != "null"
                (signed_fields if has_value else unsigned_sig_fields).append(name)
        scanned_pages = []
        image_evidence = []
        vector_evidence = []
        annotation_evidence = []
        blank_signature_pages = []
        visual_page_notes = []
        specimen_pages = []

        for number, fitz_page in enumerate(pdf, 1):
            text_page = pages[number - 1] if number - 1 < len(pages) else ""
            is_execution = number in execution_pages or bool(
                re.search(
                    r"signature|signatory|witness|execution|common seal",
                    text_page,
                    re.IGNORECASE,
                )
            )
            extracted_native = (fitz_page.get_text() or "").strip()
            image_count = len(fitz_page.get_images(full=True))
            if not extracted_native and image_count:
                scanned_pages.append(number)

            if is_execution and image_count:
                image_evidence.append(
                    f"Page {number}: image object(s) detected ({image_count}); could be logo, scan or signature image"
                )

            if is_execution and re.search(
                r"SPECIMEN|SAMPLE ONLY|DEMO\s*[- ]\s*TEST|NOT BANK ISSUED|DEMO NOT VALID",
                text_page,
                re.IGNORECASE,
            ):
                specimen_pages.append(number)

            if is_execution:
                # Count non-trivial path objects. A horizontal rule is not a
                # signature; multi-segment / curved paths are only candidates.
                drawings = fitz_page.get_drawings()
                candidate_paths = 0
                for drawing in drawings:
                    items = drawing.get("items", [])
                    non_horizontal = 0
                    for item in items:
                        kind = item[0]
                        if kind == "l" and len(item) >= 3:
                            a, b = item[1], item[2]
                            if abs(a.y - b.y) > 1.5 and abs(a.x - b.x) > 1.5:
                                non_horizontal += 1
                        elif kind in ("c", "q"):
                            non_horizontal += 1
                    rect = drawing.get("rect")
                    # Ignore large page frames and very tiny decorative dots.
                    if (
                        non_horizontal >= 2
                        and rect
                        and rect.width > 8
                        and rect.height > 3
                        and rect.width < fitz_page.rect.width * 0.75
                    ):
                        candidate_paths += 1
                if candidate_paths:
                    vector_evidence.append(
                        f"Page {number}: {candidate_paths} non-horizontal vector path group(s) in execution page; possible signature-like marks, inspect visually"
                    )

                annots = []
                for annot in fitz_page.annots() or []:
                    annot_type = annot.type[1] if annot.type else "unknown"
                    if annot_type.lower() in ("ink", "stamp", "signature"):
                        annots.append(annot_type)
                if annots:
                    annotation_evidence.append(
                        f"Page {number}: {', '.join(sorted(set(annots)))} annotation(s)"
                    )

                # Blank signature labels/underscore fields are not a signature.
                if re.search(
                    r"(?:signature|signatory|witness)[^\n]{0,100}(?:_{3,}|\.{3,})",
                    text_page,
                    re.IGNORECASE,
                ):
                    blank_signature_pages.append(number)

            labels = re.findall(
                r"(?:borrower|co[- ]?borrower|witness|lender signatory)[^\n]{0,100}",
                text_page,
                re.IGNORECASE,
            )
            if is_execution and labels:
                visual_page_notes.append(
                    f"Page {number}: "
                    + " | ".join(re.sub(r"\s+", " ", x)[:130] for x in labels[:4])
                )

        pdf.close()
    except Exception as exc:
        logger.exception("Signature check failed")
        status = "Signature classification unavailable - manual check"
        rows.append(
            {
                "Field": "Signature status",
                "Value": f"{status} ({exc})",
                "Page": None,
                "Evidence": "The PDF inspection library failed; no conclusion about signatures can be drawn.",
                "Confidence": 0.0,
                "Method": "Error / manual review",
            }
        )
        return status, rows

    # Image-only pages can hide execution wording from the text/OCR layer.
    # If no execution page was identified, report that the page identification
    # itself is uncertain rather than implying that the document has no signature.
    execution_identification_uncertain = bool(scanned_pages) and not execution_pages
    if execution_identification_uncertain:
        rows[0].update(
            {
                "Value": "Execution page not reliably identified — manual review required",
                "Page": ", ".join(map(str, scanned_pages)) or None,
                "Evidence": (
                    "Image-only scanned page(s) were detected, but execution/signature wording "
                    "was not found in extracted text. OCR may have missed printed labels or "
                    "signature areas; inspect the original page image."
                ),
                "Confidence": 0.0,
                "Method": "OCR/text-pattern search limited by image-only scan; manual page review required",
            }
        )
    rows.append(
        {
            "Field": "Execution-page identification reliability",
            "Value": (
                "Uncertain — image-only scan and no execution page identified; manual review required"
                if execution_identification_uncertain
                else (
                    "Execution/signature wording identified in extracted text"
                    if execution_pages
                    else "No image-only scan detected; no execution wording matched in extracted text"
                )
            ),
            "Page": ", ".join(map(str, scanned_pages))
            if execution_identification_uncertain
            else (", ".join(map(str, execution_pages)) or None),
            "Evidence": (
                "Automated text search cannot reliably locate execution areas on image-only pages. "
                "This is not a finding that the document is unsigned."
                if execution_identification_uncertain
                else "Reliability is based on selectable text/OCR and image-only-page detection; "
                "visually inspect scanned pages where signing is expected."
            ),
            "Confidence": 0.0
            if execution_identification_uncertain
            else (0.90 if execution_pages else 0.65),
            "Method": "Text/OCR execution-pattern detection plus native PDF text/image inspection",
        }
    )

    rows.append(
        {
            "Field": "Cryptographic PDF signature fields",
            "Value": ", ".join(signed_fields) or "None detected",
            "Page": None,
            "Evidence": "PDF form field dictionary (/FT=/Sig with a value) inspected.",
            "Confidence": 0.99 if signed_fields else 0.95,
            "Method": "PyMuPDF signature field inspection; certificate not validated",
        }
    )
    if unsigned_sig_fields:
        rows.append(
            {
                "Field": "Unsigned signature fields",
                "Value": ", ".join(unsigned_sig_fields),
                "Page": None,
                "Evidence": "Signature fields exist but contain no signature value.",
                "Confidence": 0.99,
                "Method": "PyMuPDF form field inspection",
            }
        )
    rows.append(
        {
            "Field": "Raster images on execution pages",
            "Value": "; ".join(image_evidence)
            or (
                "Not evaluated — execution page not identified"
                if execution_identification_uncertain
                else "No raster image objects detected on identified execution pages"
            ),
            "Page": None,
            "Evidence": "; ".join(image_evidence)
            or (
                "Execution page could not be located reliably, so execution-page image evidence was not evaluated."
                if execution_identification_uncertain
                else "Image objects were checked on pages containing execution/signature wording."
            ),
            "Confidence": 0.0 if execution_identification_uncertain else 0.92,
            "Method": "PyMuPDF page image-object inspection; image does not prove signature",
        }
    )
    rows.append(
        {
            "Field": "Vector signature-like marks",
            "Value": "; ".join(vector_evidence)
            or (
                "Not evaluated — execution page not identified"
                if execution_identification_uncertain
                else "No candidate non-horizontal vector paths detected on execution pages"
            ),
            "Page": None,
            "Evidence": "; ".join(vector_evidence)
            or (
                "Execution page could not be located reliably; vector signature-like marks were not evaluated."
                if execution_identification_uncertain
                else "Page drawings were examined for multi-segment/curved paths; simple horizontal lines are excluded."
            ),
            "Confidence": 0.0 if execution_identification_uncertain else 0.72,
            "Method": "PyMuPDF vector-path heuristic; inspect page visually",
        }
    )
    rows.append(
        {
            "Field": "PDF Ink / Stamp annotations",
            "Value": "; ".join(annotation_evidence)
            or (
                "Not evaluated — execution page not identified"
                if execution_identification_uncertain
                else "None detected"
            ),
            "Page": None,
            "Evidence": "; ".join(annotation_evidence)
            or (
                "Execution page could not be located reliably; execution-page annotations were not evaluated."
                if execution_identification_uncertain
                else "Annotation types on execution pages were inspected."
            ),
            "Confidence": 0.0 if execution_identification_uncertain else 0.95,
            "Method": "PyMuPDF annotation inspection",
        }
    )
    rows.append(
        {
            "Field": "Image-only scanned pages",
            "Value": ", ".join(map(str, scanned_pages)) or "None detected",
            "Page": ", ".join(map(str, scanned_pages)) or None,
            "Evidence": "Page has no selectable text but contains image object(s)."
            if scanned_pages
            else "No pages met the image-only scan heuristic.",
            "Confidence": 0.94,
            "Method": "PyMuPDF text extraction + image inspection",
        }
    )
    rows.append(
        {
            "Field": "Blank signature lines",
            "Value": ", ".join(map(str, blank_signature_pages))
            or (
                "Not evaluated — execution page not identified"
                if execution_identification_uncertain
                else "None detected in text layer"
            ),
            "Page": ", ".join(map(str, blank_signature_pages)) or None,
            "Evidence": "; ".join(visual_page_notes)[:700]
            or (
                "Execution page not identified; blank signature lines may be embedded in the scan and were not reliably evaluated."
                if execution_identification_uncertain
                else "Signature labels and blank-line markers searched in page text; image-based lines require visual review."
            ),
            "Confidence": 0.0
            if execution_identification_uncertain
            else (0.45 if scanned_pages else 0.65),
            "Method": "Text pattern search; blank lines can be image-based and require visual review",
        }
    )

    rows.append(
        {
            "Field": "Specimen / placeholder marking",
            "Value": ", ".join(map(str, specimen_pages))
            if specimen_pages
            else (
                "Not evaluated — execution page not identified"
                if execution_identification_uncertain
                else "No specimen marker found in execution-page text"
            ),
            "Page": ", ".join(map(str, specimen_pages)) or None,
            "Evidence": (
                "Execution page not identified; marker absence cannot be assessed. OCR fallback/quality limitations may also hide printed markers."
                if execution_identification_uncertain
                else "Execution-page text searched for SPECIMEN, SAMPLE ONLY, DEMO-TEST and NOT BANK ISSUED markers; OCR may miss image-based text."
            ),
            "Confidence": 0.0
            if execution_identification_uncertain
            else (0.60 if scanned_pages else 0.80),
            "Method": "Text marker search; absence does not prove authenticity",
        }
    )

    if signed_fields:
        classification = "Cryptographic signature field present; signer certificate and validity still require verification"
    elif specimen_pages and (vector_evidence or image_evidence or annotation_evidence):
        classification = "Specimen/placeholder marker and signature-like marks found; treat as test content, not executed; inspect page"
    elif specimen_pages:
        classification = "Specimen/placeholder marker found; document is marked as test content, not executed"
    elif annotation_evidence:
        classification = (
            "PDF ink/stamp annotation evidence found; manual review required"
        )
    elif vector_evidence:
        classification = (
            "Possible vector signature-like marks found; visual manual review required"
        )
    elif execution_identification_uncertain:
        classification = "Execution page not reliably identified — manual review required; no conclusion about signature status"
    elif image_evidence or scanned_pages:
        classification = "Raster/image evidence on execution or scanned pages; manual signature review required"
    elif blank_signature_pages:
        classification = "Execution fields appear blank; no signature evidence detected"
    elif execution_pages:
        classification = "Execution wording found; no signature evidence identified by automated checks; this does not prove the document is unsigned"
    else:
        classification = "No execution/signature wording identified in extracted text; this does not prove the document is unsigned; manual review if signing is expected"

    rows.append(
        {
            "Field": "Signature classification",
            "Value": classification,
            "Page": ", ".join(map(str, execution_pages)) or None,
            "Evidence": "; ".join(visual_page_notes + image_evidence + vector_evidence)[
                :900
            ]
            or (
                "Execution page not reliably identified; automated visual signature checks are not conclusive."
                if execution_identification_uncertain
                else "No visual signature indicators were identified by automated checks; review original page image."
            ),
            "Confidence": 0.90
            if signed_fields
            else (0.0 if execution_identification_uncertain else 0.55),
            "Method": "Combined text, PDF field, image, annotation and vector heuristics; not authentication",
        }
    )
    rows.append(
        {
            "Field": "Signature status",
            "Value": classification,
            "Page": ", ".join(map(str, execution_pages)) or None,
            "Evidence": "Review the cited execution pages and original image. Automated checks cannot establish that a document is unsigned, nor verify identity, intent or consent.",
            "Confidence": 0.90
            if signed_fields
            else (0.0 if execution_identification_uncertain else 0.55),
            "Method": "Automated triage only; human verification required",
        }
    )
    return classification, rows

def classify_document_text(text):
    # NFKC turns PDF ligatures (e.g. the single "ff" character) into letters.
    text_lower = unicodedata.normalize("NFKC", text or "").lower()
    if not text_lower.strip():
        return "Unknown / review", 0.0
    # A title near the start outranks keyword counts in a long document.
    title_area = " ".join(text_lower[:600].split())
    # The title that appears EARLIEST wins, so a body reference to another
    # document type ("pursuant to the Sanction Letter") cannot reclassify it.
    hits = [
        (m.start(), label)
        for title, label in TITLE_RULES
        for m in [re.search(rf"\b{title}\b", title_area)]
        if m
    ]
    if hits:
        return min(hits)[1], 0.95
    matched = {
        label: [kw for kw in kws if re.search(rf"\b{re.escape(kw)}s?\b", text_lower)]
        for label, kws in DOCUMENT_KEYWORDS.items()
    }
    label, hits = max(
        matched.items(),
        key=lambda i: (len(i[1]), sum(len(k) for k in i[1])),
    )
    if not hits:
        return "Unknown / review", 0.0
    return label, round(min(0.95, 0.45 + 0.15 * len(hits)), 2)

def classify_sensitive_data(text):
    text = text or ""
    findings = []
    # Aadhaar: exactly 12 digits, not part of a longer number or an amount.
    if re.search(r"(?<![\d,.])\d{4}\s?\d{4}\s?\d{4}(?![\d,.])", text):
        findings.append("Aadhaar-like 12-digit pattern")
    # PAN is always upper case; matching case-insensitively gave false hits.
    if re.search(r"\b[A-Z]{5}\d{4}[A-Z]\b", text):
        findings.append("PAN-like pattern")
    # Full (8-18 digits) or masked (e.g. XXXX-XXXX-9012, ****9012) numbers.
    if re.search(
        r"(?:\baccount|\ba/c)\s*(?:no\b\.?|number\b)?\s*[:\-]?\s*"
        r"(?:\d{8,18}|(?:[X*]{2,}[ \-]?)+\d{3,6})\b",
        text,
        re.IGNORECASE,
    ):
        findings.append("Bank account-like pattern")
    if re.search(
        r"\b(?:loan account|borrowers?|salary|bank statement|customer id|sanction(?:ed)?|"
        r"disbursement|collateral|property|processing fee|emi|hypothecat\w*|credit facility)\b",
        text,
        re.IGNORECASE,
    ):
        findings.append("Financial-like pattern")
    if re.search(
        r"\b(?:mobile|phone|contact)\s*(?:no\.?)?\s*[:\-]?\s*(?:\+91[- ]?)?[6-9]\d{9}\b",
        text,
        re.IGNORECASE,
    ):
        findings.append("Indian mobile-like pattern")
    if findings:
        return "Sensitive: " + "; ".join(findings)
    return "Unclassified - review"

def count_real_words(text):
    """Count word-like tokens of 4+ letters (garbage OCR also scores high here)."""
    return len(re.findall(r"[A-Za-z]{4,}", text or ""))

def extract_agreement_fields(text):
    """Extract corporate and retail home-loan fields with page-level evidence."""
    pages = _normalise_pages(text)
    full_text, page_of = _join_pages(pages)
    rows = []

    def find(patterns, flags=re.IGNORECASE):
        if isinstance(patterns, str):
            patterns = [patterns]
        for pattern in patterns:
            match = re.search(pattern, full_text, flags)
            if match:
                value = re.sub(r"\s+", " ", match.group(1)).strip(" \t\r\n:;,.")
                return value, page_of(match.start(1)), match
        return None, None, None

    # Strong label-to-value patterns for common Indian home-loan agreements,
    # including table extraction where the label and value are on separate lines.
    extracted = {}
    extracted["Agreement / loan account number"] = find(
        [
            r"Agreement\s*/\s*Loan Account\s*No\.?\s*([A-Z0-9][A-Z0-9/._-]{5,60})",
            r"Loan Account Number\s*[:\-]?\s*([A-Z0-9][A-Z0-9/._-]{5,60})",
            r"Agreement Number\s*[:\-]?\s*([A-Z0-9][A-Z0-9/._-]{5,60})",
        ]
    )
    extracted["Agreement place and date"] = find(
        [
            r"Execution date\s*/\s*place\s+(.{5,150}?)(?=\s+e-Stamp date)",
            r"Date\s*&\s*Place of Execution\s*[:\-]?\s*(.{5,150}?)(?=\s+Stamp|\s+Agreement)",
            r"THIS AGREEMENT made at\s+(.{3,100}?\b(?:19|20)\d{2})",
        ]
    )
    extracted["Borrower"] = find(
        [
            r"Borrowers\s+([A-Z][A-Za-z.'-]+(?:\s+[A-Z][A-Za-z.'-]+){1,2})\s+\(primary\)",
            r"First\s*/\s*second parties\s+([A-Z][A-Za-z.'-]+(?:\s+[A-Za-z][A-Za-z.'-]+){1,2})\s*/\s*[A-Z][A-Za-z.'-]+(?:\s+[A-Za-z][A-Za-z.'-]+){1,2}",
            r"Borrower\s*/\s*co-borrower\s+([A-Z][A-Za-z.'-]+(?:\s+[A-Z][A-Za-z.'-]+){1,3})\s*/",
            r"Borrower\s*:\s*([A-Z][A-Za-z.'-]+(?:\s+[A-Z][A-Za-z.'-]+){1,3})\s+Signature",
            r"Primary Borrower\s*[:\-]?\s*([A-Z][A-Za-z.'-]+(?:\s+(?!Co-?\s*borrower\b)[A-Z][A-Za-z.'-]+){1,2})",
        ]
    )
    extracted["Co-borrower"] = find(
        [
            r"Borrowers\s+[A-Z][A-Za-z.'-]+(?:\s+[A-Za-z][A-Za-z.'-]+){1,2}\s+\(primary\);\s*([A-Z][A-Za-z.'-]+(?:\s+[A-Za-z][A-Za-z.'-]+){1,2})\s+\(co-borrower\)",
            r"First\s*/\s*second parties\s+[A-Z][A-Za-z.'-]+(?:\s+[A-Za-z][A-Za-z.'-]+){1,2}\s*/\s*([A-Z][A-Za-z.'-]+(?:\s+[A-Za-z][A-Za-z.'-]+){1,2})(?=\s+Stamp names)",
            r"Co-borrower\s*:\s*([A-Z][A-Za-z.'-]+(?:\s+[A-Z][A-Za-z.'-]+){1,3})\s+Signature",
            r"Borrower\s*/\s*co-borrower\s+[A-Z][A-Za-z.'-]+(?:\s+[A-Z][A-Za-z.'-]+){1,3}\s*/\s*([A-Z][A-Za-z.'-]+(?:\s+[A-Z][A-Za-z.'-]+){1,3})",
        ]
    )
    extracted["Lender"] = find(
        [
            r"Registered name\s+([A-Z][A-Z0-9&.' -]{5,100}?)(?=\s+[A-Z][a-z]+\s+[A-Z][a-z]+\s+\((?:primary|co-borrower)\)|\s+CIN|\s+RBI|\s+Registered office)",
            r"^([A-Z][A-Z0-9&.' -]{5,100}?(?:BANK|FINANCE COMPANY|HOUSING FINANCE COMPANY))\s+HOME LOAN AGREEMENT",
        ]
    )
    extracted["Loan amount"] = find(
        [
            r"Sanctioned amount\s+((?:INR|Rs\.?|₹)\s*[\d,]+(?:\s*\([^)]{5,180}\))?)",
            r"Sanctioned Loan Amount\s*[:\-]?\s*((?:INR|Rs\.?|₹)\s*[\d,]+(?:\.\d{1,2})?)",
            r"Loan Amount\s*[:\-]?\s*((?:INR|Rs\.?|₹)\s*[\d,]+(?:\.\d{1,2})?)",
            r"term loan of\s*((?:INR|Rs\.?|₹)\s*[\d,]+)",
        ]
    )
    extracted["Interest spread"] = find(
        [
            r"benchmark\s+([\d.]+\s*%\s*\+\s*spread\s+[\d.]+\s*%\s*=\s*ROI\s+[\d.]+\s*%\s*p\.?a\.?)",
            r"Spread of\s+(\d+)\s+basis points above the\s+(.{3,50}?Base Rate)",
        ]
    )
    extracted["Base rate stated"] = find(
        [
            r"(?:demo\s+)?benchmark\s+([\d.]+\s*%)",
            r"present .{0,30}?Base Rate is\s*([\d.]+\s*%)",
            r"Repo Rate\s*[:=]?\s*([\d.]+\s*%)",
        ]
    )
    extracted["Liquidated damages"] = find(
        [
            r"late installment charge\s+(INR\s*[\d,]+\s+per\s+overdue\s+installment)",
            r"liquidated damages at the rate of\s*([\d.]+\s*%.{0,40}?per annum)",
            r"(?:Penal Charges|Late Payment Charges)\s*[:\-]?\s*([^.;]{3,150})",
        ]
    )
    extracted["Repayment terms"] = find(
        [
            r"Tenure\s*/\s*installments\s+(\d+\s*months?\s*/\s*\d+\s*monthly installments?)",
            r"EMI\s*/\s*cycle\s+(INR\s*[\d,]+\s+per month[^.]{0,100})",
            r"repay the principal amount of the Loan in\s*(.{10,220}?)\s*as under",
        ]
    )
    extracted["Guarantors"] = find(
        [
            r"Guarantor\s*:\s*(Not applicable|N/?A|[^.]{3,100})",
            r"guarantees to be provided by the\s*(.{10,250}?);?\s*\(ii\)",
        ]
    )
    extracted["Board resolution date"] = find(
        [
            r"Board Resolution[^.\n]{0,80}?((?:\d{1,2}[ ./-][A-Za-z0-9]{3,9}[ ./-]\d{4})|(?:\d{1,2}[./-]\d{1,2}[./-]\d{4}))",
            r"Resolution of its Board of Directors passed in that behalf on the\s*(.{5,40}?\b(?:19|20)\d{2})",
        ]
    )
    extracted["Borrower seal witness"] = find(
        [
            r"Witness\s*1\s*name/address/signature\s*[:\-]?\s*([A-Z][A-Za-z.' -]{2,70})(?=\s+Witness|\s+Co-borrower|\s+Lender)",
            r"affixed in the presence of\s*((?:Shri|Smt|Mr|Mrs|Ms)\.?\s*.{3,100}?(?:Holder|Signatory|Director|Secretary))",
        ]
    )
    # If the document has witness signature lines but no names filled in, report
    # a blank execution field rather than incorrectly calling it an OCR miss.
    blank_witness = re.search(
        r"(Witness\s*[12]\s*name/address/signature\s*[:\-]?\s*_{4,})",
        full_text,
        re.IGNORECASE,
    )
    if not extracted["Borrower seal witness"][0] and blank_witness:
        extracted["Borrower seal witness"] = (
            "Witness name not filled (blank execution field)",
            page_of(blank_witness.start(1)),
            blank_witness,
        )
    extracted["Lender signatory"] = find(
        [
            r"Lender signatory\s+Name\s*:\s*([A-Z][A-Za-z.' -]{2,50}?)(?=\s+Designation|\s+Employee ID|\s+Signature|$)",
            r"SIGNED AND DELIVERED.{0,80}?hand of\s+((?:Shri|Smt|Mr|Mrs|Ms)\.?\s*.{3,60}?)\s+an? authori[sz]ed",
        ]
    )

    # Retail-only fields, kept separate from company-only requirements.
    retail = {
        "Home loan: Agreement / loan account number": extracted[
            "Agreement / loan account number"
        ],
        "Home loan: Borrower": extracted["Borrower"],
        "Home loan: Co-borrower": extracted["Co-borrower"],
        "Home loan: Lender": extracted["Lender"],
        "Home loan: Agreement date and place": extracted["Agreement place and date"],
        "Home loan: Sanctioned loan amount": extracted["Loan amount"],
        "Home loan: Benchmark and spread": extracted["Interest spread"],
        "Home loan: Base rate / benchmark": extracted["Base rate stated"],
        "Home loan: Penal / liquidated damages": extracted["Liquidated damages"],
        "Home loan: Repayment terms": extracted["Repayment terms"],
        "Home loan: Guarantor": extracted["Guarantors"],
        "Home loan: Board resolution date": extracted["Board resolution date"],
        "Home loan: Witness": extracted["Borrower seal witness"],
        "Home loan: Lender signatory": extracted["Lender signatory"],
    }

    # Fill legacy corporate labels from retail evidence when the same concept
    # is present. Company-only fields are N/A for a natural-person borrower.
    legacy_map = {
        "Agreement place and date": "Agreement place and date",
        "Borrower": "Borrower",
        "Lender": "Lender",
        "Loan amount": "Loan amount",
        "Interest spread": "Interest spread",
        "Base rate stated": "Base rate stated",
        "Liquidated damages": "Liquidated damages",
        "Repayment terms": "Repayment terms",
        "Guarantors": "Guarantors",
        "Board resolution date": "Board resolution date",
        "Borrower seal witness (named in text)": "Borrower seal witness",
        "Lender signatory (named in text)": "Lender signatory",
    }
    individual = bool(
        re.search(
            r"(?:Borrower|Co-borrower)\s*:\s*[A-Z][a-z]+\s+[A-Z][a-z]+",
            full_text,
            re.IGNORECASE,
        )
    ) or bool(
        re.search(
            r"First\s*/\s*second parties\s+[A-Z][a-z]+\s+[A-Z][a-z]+",
            full_text,
            re.IGNORECASE,
        )
    )
    for field, pattern in AGREEMENT_FIELDS:
        value, page_number, match = find(pattern)
        review = (
            "VERIFY against source page" if match else "MISSING - check wording / OCR"
        )
        if field in legacy_map and (
            not match or value == "Not found - review" or individual
        ):
            source_value, source_page, source_match = extracted[legacy_map[field]]
            if source_value:
                value, page_number, match = source_value, source_page, source_match
                review = "Extracted from home-loan wording - verify"
        if (
            not match
            and individual
            and field in ("Borrower company ID (CIN)", "Board resolution date")
        ):
            value, review = (
                "Not applicable - individual borrower",
                "N/A - individual borrower",
            )
        if not match and field == "Total loan (all lenders)":
            value, review = (
                "Not separately stated in this agreement",
                "Not separately stated - no aggregate amount located",
            )
        if (
            field == "Borrower seal witness (named in text)"
            and value
            and "blank execution field" in value.lower()
        ):
            review = "MANUAL EXECUTION REVIEW - witness line is blank; no name stated"
        rows.append(
            {
                "Field": field,
                "Value": value or "Not found - review",
                "Page": page_number,
                "Review": review,
            }
        )

    # Add retail fields. For absent fields, report explicit N/A only when the
    # document says so; otherwise leave a review status rather than guessing.
    for field, (value, page_number, match) in retail.items():
        review = (
            "Extracted - verify against source page"
            if value
            else "MISSING - check wording / OCR"
        )
        if (
            field in ("Home loan: Guarantor",)
            and value
            and re.search(r"not applicable|^n/?a$", value, re.IGNORECASE)
        ):
            review = "N/A stated in document"
        if (
            field == "Home loan: Witness"
            and value
            and "blank execution field" in value.lower()
        ):
            review = "MANUAL EXECUTION REVIEW - witness line is blank; no name stated"
        if field == "Home loan: Board resolution date" and individual and not value:
            value, review = (
                "Not applicable - individual borrower",
                "N/A - individual borrower",
            )
        rows.append(
            {
                "Field": field,
                "Value": value or "Not found - review",
                "Page": page_number,
                "Review": review,
            }
        )

    # Additional label/value fields common to retail housing agreements.
    extras = [
        ("Home loan: EMI", r"EMI\s*/\s*cycle\s+(?:INR|₹|Rs\.?)\s*([\d,]+)\s+per month"),
        (
            "Home loan: EMI",
            r"(?:Monthly EMI|Indicative monthly EMI|EMI)\s*[:\-]?\s*(?:INR|₹|Rs\.?)\s*([\d,]+)",
        ),
        ("Home loan: Tenure", r"Tenure\s*/\s*installments\s+(\d+\s*months?)"),
        ("Home loan: EMI start date", r"EMI start\s+(\d{1,2}\s+[A-Za-z]+\s+\d{4})"),
        (
            "Home loan: Property address",
            r"Full address\s+(Apartment\s+.{20,260}?\bIndia)",
        ),
        ("Home loan: CTS / survey number", r"CTS\s*/\s*survey\s+CTS\s+([A-Z0-9/.-]+)"),
        (
            "Home loan: Mandate / debit limit",
            r"Maximum debit limit\s+(INR\s*[\d,]+\s+per month)",
        ),
    ]
    extra_rows = {}
    for field, pattern in extras:
        value, page_number, match = find(pattern)
        already_found = field in extra_rows and extra_rows[field]["Review"].startswith(
            "Extracted"
        )
        if match and not already_found:
            extra_rows[field] = {
                "Field": field,
                "Value": value,
                "Page": page_number,
                "Review": "Extracted - verify against source page",
            }
        elif field not in extra_rows:
            extra_rows[field] = {
                "Field": field,
                "Value": "Not found - review",
                "Page": None,
                "Review": "MISSING - check wording / OCR",
            }
    rows.extend(extra_rows.values())

    # Repayment schedule records if the PDF includes a tabular amortisation schedule.
    schedule = list(
        re.finditer(
            r"\b(\d{1,3}) (\d{1,2} ?- ?[A-Za-z]{3} ?- ?\d{4}) (\d+\.\d{2}) (\d+\.\d{2}|-)(?=\s|$)",
            full_text,
        )
    )
    for match in schedule:
        number, date, amount, balance = match.groups()
        rows.append(
            {
                "Field": f"Repayment instalment {number}",
                "Value": f"Date {date.replace(' ', '')}; amount {amount}; outstanding {balance}",
                "Page": page_of(match.start()),
                "Review": "VERIFY schedule row",
            }
        )
    if schedule:
        total = sum(float(match.group(3)) for match in schedule)
        rows.append(
            {
                "Field": "Repayment schedule check",
                "Value": f"{len(schedule)} rows read; instalments add up to {total:.2f}",
                "Page": page_of(schedule[0].start()),
                "Review": "VERIFY against repayment schedule",
            }
        )
    return _merge_core_rows(
        _evidence_for_extracted_rows(rows, pages),
        extract_core_loan_fields(text, "loan agreement"),
    )

def extract_core_loan_fields(text, source_label="document"):
    """Bounded, label-aware extraction of the six canonical comparison fields.

    Each field is extracted independently, so one pattern can never consume the next
    field's label. Always returns one row per field (a 'Not found' row if absent)."""
    pages = _normalise_pages(text)
    full_text, page_of = _join_pages(pages)
    full_text = re.sub(
        r"[\u2010-\u2015\u2212]", "-", full_text
    )  # same length: offsets stay valid
    valid_name = lambda v: len(v.split()) >= 2
    specs = [
        ("Borrower name", _BORROWER_PATTERNS, valid_name, 0),
        ("Co-borrower name", _COBORROWER_PATTERNS, valid_name, 0),
        (
            "Loan amount",
            _AMOUNT_PATTERNS,
            lambda v: (_parse_money(v) or 0) >= 1000,
            re.IGNORECASE,
        ),
        (
            "Interest rate / ROI",
            _RATE_PATTERNS,
            lambda v: _parse_rate(v) is not None,
            re.IGNORECASE,
        ),
        (
            "Loan tenure",
            _TENURE_PATTERNS,
            lambda v: _parse_tenure_months(v) is not None,
            re.IGNORECASE,
        ),
        ("EMI", _EMI_PATTERNS, lambda v: (_parse_money(v) or 0) >= 100, re.IGNORECASE),
    ]
    rows = []
    for field, patterns, validator, flags in specs:
        value, match = _first_valid_match(full_text, patterns, validator, flags)
        if match:
            pos = match.start(match.lastindex or 0)
            rows.append(
                {
                    "Field": field,
                    "Value": value,
                    "Page": page_of(pos),
                    "Review": "Extracted - verify against source page",
                    "Evidence": _clean_evidence_snippet(
                        full_text, match.start(), match.end()
                    ),
                    "Confidence": 0.90,
                    "Method": f"Canonical core-field extraction ({source_label})",
                }
            )
        else:
            rows.append(
                {
                    "Field": field,
                    "Value": "Not found - review",
                    "Page": None,
                    "Review": "MISSING - check wording / OCR",
                    "Evidence": "No matching source text found. The field may be absent, worded differently, or missed by OCR; check the original page.",
                    "Confidence": 0.0,
                    "Method": f"Canonical core-field extraction ({source_label}); no evidence match",
                }
            )
    return _apply_line_aware_names(text, rows, source_label)

def extract_document_text(filename, content, progress_callback=None):
    """Return (text, status message) for a document's bytes; callback receives progress updates."""
    global OCR_ENGINE
    try:
        settings_conn = _workflow_db()
        saved_engine = settings_conn.execute(
            "SELECT setting_value FROM workspace_settings WHERE setting_key='ocr_engine_mode'"
        ).fetchone()
        settings_conn.close()
        if saved_engine:
            OCR_ENGINE = {
                "Auto (PaddleOCR with fallback)": "auto",
                "Tesseract fallback": "tesseract",
                "PaddleOCR preferred": "paddle",
            }.get(saved_engine[0], OCR_ENGINE)
    except Exception:
        pass
    extension = Path(filename).suffix.lower()

    if extension == ".txt":
        return content.decode("utf-8", errors="replace"), "Text file"

    if extension == ".csv":
        try:
            frame = pd.read_csv(BytesIO(content), dtype=str, keep_default_na=False)
            return frame.to_string(index=False), "CSV table extracted"
        except Exception as exc:
            return "", f"CSV extraction error: {exc}"

    if extension == ".xlsx":
        try:
            sheets = pd.read_excel(BytesIO(content), sheet_name=None, dtype=str)
            pieces = []
            for sheet_name, frame in sheets.items():
                pieces.append(f"Sheet: {sheet_name}")
                pieces.append(frame.fillna("").to_string(index=False))
            return "\n".join(pieces), "XLSX workbook extracted"
        except Exception as exc:
            return "", f"XLSX extraction error: {exc}"

    if extension == ".docx":
        try:
            from docx import Document

            doc = Document(BytesIO(content))
            lines = [paragraph.text for paragraph in doc.paragraphs]
            for table in doc.tables:
                for row in table.rows:
                    lines.append(" | ".join(cell.text for cell in row.cells))
            return "\n".join(lines), "DOCX text extracted"
        except Exception as exc:
            return "", f"DOCX extraction unavailable: {exc}"

    if extension == ".pdf":
        try:
            import fitz  # PyMuPDF

            pdf = fitz.open(stream=content, filetype="pdf")
            if len(pdf) > MAX_PDF_PAGES:
                return "", f"PDF over {MAX_PDF_PAGES}-page scan limit"

            output = []
            ocr_pages = 0
            ocr_errors = {}
            ocr_engine_warnings = {}
            for number, page in enumerate(pdf, 1):
                if progress_callback:
                    progress_callback(
                        f"{Path(filename).name}: page {number}/{len(pdf)}"
                    )
                text = page.get_text("text") or ""
                needs_ocr = len(text.strip()) < 80 or (
                    ocr_quality(text) < 0.08 and count_real_words(text) < 20
                )
                if needs_ocr:
                    page_errors = []
                    best_ocr = ""
                    engine_order = (
                        ["paddle", "tesseract"]
                        if OCR_ENGINE in ("auto", "paddle")
                        else ["tesseract", "paddle"]
                    )
                    for engine_name in engine_order:
                        try:
                            if engine_name == "paddle":
                                candidate = _ocr_scanned_page_paddle(page)
                            else:
                                import pytesseract

                                _configure_tesseract(pytesseract)
                                candidate = _ocr_scanned_page(page, pytesseract)
                            # Prefer readable word content, then useful text length.
                            candidate_score = (
                                ocr_quality(candidate),
                                count_real_words(candidate),
                                len(candidate.strip()),
                            )
                            best_score = (
                                ocr_quality(best_ocr),
                                count_real_words(best_ocr),
                                len(best_ocr.strip()),
                            )
                            if candidate_score > best_score:
                                best_ocr = candidate
                            if (
                                len(best_ocr.strip()) >= 120
                                and ocr_quality(best_ocr) >= MIN_OCR_QUALITY
                            ):
                                break
                        except Exception as exc:
                            page_errors.append(f"{engine_name.title()}OCR: {exc}")
                            logger.info(
                                "%s OCR failed on page %s: %s", engine_name, number, exc
                            )
                    if len(best_ocr.strip()) > len(text.strip()) and ocr_quality(
                        best_ocr
                    ) >= ocr_quality(text):
                        text = best_ocr
                    if best_ocr.strip():
                        ocr_pages += 1
                    if page_errors:
                        # Keep fallback/runtime errors visible even when another engine
                        # produced text; recovered OCR is not silently presented as clean.
                        ocr_engine_warnings[number] = " | ".join(page_errors)
                    if not best_ocr.strip() and page_errors:
                        ocr_errors[number] = " | ".join(page_errors)
                output.append(text.replace("\f", " "))
            if ocr_errors:
                failed_pages = ", ".join(
                    str(page_num) for page_num in sorted(ocr_errors)
                )
                error_summary = next(iter(ocr_errors.values()))[:160]
                if any(page_text.strip() for page_text in output):
                    status = (
                        f"Partial OCR: failed on {len(ocr_errors)} of {len(output)} pages "
                        f"(pages {failed_pages}); other pages extracted. "
                        f"Engine detail: {error_summary}"
                    )
                else:
                    status = (
                        f"OCR FAILED on {len(ocr_errors)} of {len(output)} pages "
                        f"(pages {failed_pages}): {error_summary}"
                    )
            elif ocr_engine_warnings:
                warning_pages = ", ".join(
                    str(page_num) for page_num in sorted(ocr_engine_warnings)
                )
                warning_detail = next(iter(ocr_engine_warnings.values()))[:180]
                status = (
                    f"OCR completed with engine fallback warnings on {len(ocr_engine_warnings)} page(s) "
                    f"(pages {warning_pages}); review OCR output. Engine detail: {warning_detail}"
                )
            elif ocr_pages:
                status = f"PDF text + OCR run on {ocr_pages} of {len(output)} pages"
            else:
                status = "PDF text extracted (OCR not needed)"
            return "\f".join(output), status
        except Exception as exc:
            # PyMuPDF is the only PDF reader; a failure is reported, not guessed around.
            return "", f"PDF reader unavailable: {type(exc).__name__}"

    if extension in IMAGE_EXTENSIONS:
        try:
            from PIL import Image

            image = Image.open(BytesIO(content)).convert("RGB")
            engine_order = (
                ["paddle", "tesseract"]
                if OCR_ENGINE in ("auto", "paddle")
                else ["tesseract", "paddle"]
            )
            errors = []
            for engine_name in engine_order:
                try:
                    if engine_name == "tesseract":
                        import pytesseract

                        _configure_tesseract(pytesseract)
                        text = pytesseract.image_to_string(
                            image, lang=os.environ.get("TESSERACT_LANG", "eng")
                        )
                    else:
                        import fitz

                        # Put the image into a temporary page for shared PaddleOCR handling.
                        temp_pdf = fitz.open()
                        page = temp_pdf.new_page(width=image.width, height=image.height)
                        image_bytes = BytesIO()
                        image.save(image_bytes, format="PNG")
                        page.insert_image(page.rect, stream=image_bytes.getvalue())
                        text = _ocr_scanned_page_paddle(page)
                        temp_pdf.close()
                    if len(text.strip()) >= 20:
                        return text, f"Image OCR ({engine_name.title()}OCR)"
                except Exception as exc:
                    errors.append(f"{engine_name}: {exc}")
                    logger.info("%s image OCR unavailable: %s", engine_name, exc)
            return "", "Image OCR returned no text; " + " | ".join(errors)[:300]
        except Exception as exc:
            return "", f"Image OCR unavailable: {exc}"

    return "", "Unsupported file type"

def extract_hypothecation_fields(text):
    """Return rows for a hypothecation deed. Every value comes from OCR: verify."""
    full_text, page_of = _join_pages(_normalise_pages(text))
    rows = []
    for field, pattern in HYPOTHECATION_FIELDS:
        match = re.search(pattern, full_text, re.IGNORECASE)
        if match:
            rows.append(
                {
                    "Field": field,
                    "Value": re.sub(r"\s+", " ", match.group(1)).strip(" .,;"),
                    "Page": page_of(match.start(1)),
                    "Review": "VERIFY - OCR value",
                }
            )
        else:
            rows.append(
                {
                    "Field": field,
                    "Value": "Not found - review",
                    "Page": None,
                    "Review": "MISSING - enter by hand",
                }
            )
    return rows

def extract_repayment_schedule_fields(text):
    """Extract repayment schedule rows with page references and review evidence."""
    pages = _normalise_pages(text)
    full_text, page_of = _join_pages(pages)
    pattern = (
        r"\b(\d{1,3}) (\d{1,2} ?- ?[A-Za-z]{3} ?- ?\d{4}) "
        r"(\d+\.\d{2}) (\d+\.\d{2}|-)(?=\s|$)"
    )
    matches = list(re.finditer(pattern, full_text))
    rows = []

    for match in matches:
        number, date, amount, balance = match.groups()
        rows.append(
            {
                "Field": f"Repayment instalment {number}",
                "Value": (
                    f"Date {re.sub(r'\\s+', '', date)}; amount {amount}; "
                    f"outstanding {balance}"
                ),
                "Page": page_of(match.start()),
                "Review": "VERIFY schedule row against source page",
                "Evidence": _clean_evidence_snippet(
                    full_text, match.start(), match.end()
                ),
                "Confidence": 0.85,
                "Method": "Repayment schedule table pattern extraction",
            }
        )

    if matches:
        total = sum(float(match.group(3)) for match in matches)
        rows.append(
            {
                "Field": "Repayment schedule check",
                "Value": f"{len(matches)} rows read; instalments add up to {total:.2f}",
                "Page": page_of(matches[0].start()),
                "Review": "VERIFY total against the repayment schedule",
                "Evidence": "; ".join(
                    _clean_evidence_snippet(full_text, match.start(), match.end())
                    for match in matches[:5]
                ),
                "Confidence": 0.75,
                "Method": "Repayment schedule row count and total",
            }
        )
    else:
        rows.append(
            {
                "Field": "Repayment schedule",
                "Value": "Not found - review",
                "Page": None,
                "Review": "MISSING - check schedule layout / OCR",
                "Evidence": "No matching dated repayment schedule rows found.",
                "Confidence": 0.0,
                "Method": "Repayment schedule table pattern extraction",
            }
        )

    return rows

def extract_sanction_letter_fields(text):
    """Extract key home-loan sanction fields with source-page evidence."""
    pages = _normalise_pages(text)
    full_text, page_of = _join_pages(pages)
    rows = []

    patterns = [
        (
            "Borrower name",
            [
                r"Primary Borrower\s*[:\-]?\s*([A-Z][A-Za-z.'-]+(?:\s+[A-Z][A-Za-z.'-]+){1,2}?)(?=\s+Co-borrower\b|\s+Application\b|\s+Loan\b|$)",
                r"(?<!Co-)Borrower name\s*[:\-]?\s*([A-Z][A-Za-z.'-]+(?:\s+[A-Za-z.'-]+){1,2}?)(?=\s+Co-borrower\b|\s+Application\b|\s+Loan\b|$)",
                r"Applicant name\s*[:\-]?\s*([A-Z][A-Za-z.'-]+(?:\s+[A-Za-z.'-]+){1,2}?)(?=\s+Co-borrower\b|\s+Application\b|\s+Loan\b|$)",
            ],
        ),
        (
            "Co-borrower name",
            [
                r"Co-borrower name\s*[:\-]?\s*([A-Z][A-Za-z.'-]+(?:\s+[A-Za-z.'-]+){1,3})",
            ],
        ),
        (
            "Loan amount",
            [
                r"Sanctioned loan amount\s*[:\-]?\s*((?:INR|Rs\.?|₹)\s*[\d,]+)",
                r"Sanctioned amount\s*[:\-]?\s*((?:INR|Rs\.?|₹)\s*[\d,]+)",
                r"Loan amount\s*[:\-]?\s*((?:INR|Rs\.?|₹)\s*[\d,]+)",
            ],
        ),
        (
            "Interest rate / ROI",
            [
                r"Rate of interest(?:\s*\(ROI\))?\s*[:\-]?\s*([\d.]+\s*%\s*(?:per annum|p\.?a\.?)?)",
                r"Interest rate(?:\s*\(ROI\))?\s*[:\-]?\s*([\d.]+\s*%\s*(?:per annum|p\.?a\.?)?)",
                r"ROI\s*[:\-]?\s*([\d.]+\s*%)",
            ],
        ),
        (
            "Loan tenure",
            [
                r"Loan tenure\s*[:\-]?\s*(\d+\s*months?(?:\s*\([^)]*\))?)",
                r"Tenure\s*[:\-]?\s*(\d+\s*(?:months?|years?))",
            ],
        ),
        (
            "EMI",
            [
                r"(?:Indicative monthly EMI|Monthly EMI|EMI)\s*[:\-]?\s*((?:INR|Rs\.?|₹)\s*[\d,]+)",
            ],
        ),
    ]

    for field, field_patterns in patterns:
        match = None
        for pattern in field_patterns:
            match = re.search(pattern, full_text, re.IGNORECASE)
            if match:
                break

        value = (
            re.sub(r"\s+", " ", match.group(1)).strip(" :;,.")
            if match
            else "Not found - review"
        )
        page = page_of(match.start(1)) if match else None

        rows.append(
            {
                "Field": field,
                "Value": value,
                "Page": page,
                "Review": (
                    "Extracted - verify against source page"
                    if match
                    else "MISSING - check wording / OCR"
                ),
                "Evidence": (
                    match.group(0)[:300]
                    if match
                    else "No matching source text found. Check original document and OCR."
                ),
                "Confidence": 0.90 if match else 0.0,
                "Method": "Sanction letter label-based extraction",
            }
        )

    return rows

def find_tesseract_executable():
    """Find the native Tesseract executable without assuming PATH is configured."""
    configured = os.environ.get("TESSERACT_CMD", "").strip()
    candidates = []
    if configured:
        candidates.append(Path(configured))
    path_candidate = shutil.which("tesseract")
    if path_candidate:
        candidates.append(Path(path_candidate))
    candidates.extend(DEFAULT_TESSERACT_PATHS)
    for candidate in candidates:
        try:
            if candidate.is_file():
                return str(candidate.resolve())
        except OSError:
            continue
    return None

def is_stamp_paper(text):
    """True when every page that has text looks like a stamp certificate."""
    pages = [page for page in _normalise_pages(text) if page]
    return bool(pages) and all(
        re.search(STAMP_PATTERN, page, re.IGNORECASE) for page in pages
    )

def ocr_quality(text):
    """Share of 3+ letter tokens that are common English/loan words (0 to 1).

    Garbage OCR produces many word-like tokens, so counting words is not
    enough; real text contains many everyday words such as "the" and "of".
    """
    tokens = re.findall(r"[A-Za-z]{3,}", text or "")
    if not tokens:
        return 0.0
    return sum(t.lower() in COMMON_WORDS for t in tokens) / len(tokens)

def run_yolo_detection(filename, content):
    """Optional YOLO detection; requires trained weights in YOLO_MODEL_PATH."""
    model_path = os.environ.get("YOLO_MODEL_PATH", "").strip()
    if not model_path:
        return "Detection not performed - YOLO is disabled until YOLO_MODEL_PATH points to a trained model weights file"

    extension = Path(filename).suffix.lower()
    try:
        from ultralytics import YOLO

        if extension == ".pdf":
            import fitz

            pdf = fitz.open(stream=content, filetype="pdf")
            if not len(pdf):
                return "No pages"
            pix = pdf[0].get_pixmap(matrix=fitz.Matrix(1.5, 1.5), alpha=False)
            image_bytes = pix.tobytes("png")
            suffix = ".png"
        elif extension in IMAGE_EXTENSIONS:
            image_bytes = content
            suffix = extension
        else:
            return "Not applicable"

        # Close the file before predicting so this also works on Windows.
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as temp_file:
            temp_file.write(image_bytes)
            temp_path = temp_file.name
        try:
            model = YOLO(model_path)
            result = model.predict(temp_path, conf=0.25, verbose=False)[0]
        finally:
            os.unlink(temp_path)

        labels = []
        if result.boxes is not None:
            for box in result.boxes:
                class_id = int(box.cls.item())
                confidence = float(box.conf.item())
                labels.append(
                    f"{result.names.get(class_id, class_id)} ({confidence:.2f})"
                )
        return "; ".join(labels) if labels else "No configured object detected"
    except Exception as exc:
        return f"YOLO unavailable/error: {exc}"

def vote_stamp_fields(content, text, ocr_status=""):
    """Extract e-stamp candidates, explicitly separating OCR misses from absence.

    Agreement between reads is NOT proof of accuracy: the reads use the same
    scan and OCR engine. ID numbers are always marked for visual verification.
    """
    rows = [
        {
            "Field": "WARNING",
            "Value": "Stamp values come from OCR and can be wrong - verify against the page",
            "Page": None,
        }
    ]
    try:
        import fitz

        pdf = fitz.open(stream=content, filetype="pdf")
    except Exception:
        logger.exception("Could not reopen PDF for extra OCR reads")
        pdf = None

    pages = (text or "").split("\f")
    for number, page_text in enumerate(pages, 1):
        if not re.search(STAMP_PATTERN, " ".join(page_text.split()), re.IGNORECASE):
            continue
        texts = [page_text]
        if pdf is not None:
            try:
                texts += _stamp_ocr_variants(pdf[number - 1])
            except Exception as exc:
                logger.warning("Extra OCR reads failed on page %s: %s", number, exc)
        # The enlarged reads come first so that they win a tie.
        reads = [_normalise_pages(t)[0] for t in texts[1:] + texts[:1]]

        for field, pattern in STAMP_FIELDS:
            values = []
            for read in reads:
                match = re.search(pattern, read, re.IGNORECASE)
                if match:
                    values.append(match.group(1).strip().rstrip("."))
            is_id = field in ("Stamp certificate number", "Unique document reference")
            if not values:
                value = "Not detected by OCR - visual review required"
                if any(
                    flag in (ocr_status or "").lower()
                    for flag in (
                        "fallback",
                        "ocr failed",
                        "partial ocr",
                        "runtime error",
                    )
                ):
                    review = (
                        "OCR unreliable/fallback reported - inspect original page; "
                        "field absence is NOT confirmed; enter manually if needed"
                    )
                else:
                    review = (
                        "NOT DETECTED BY OCR - inspect original page; "
                        "OCR miss does not confirm field absence"
                    )
            else:
                counts = Counter(v.upper() for v in values)
                top, votes = counts.most_common(1)[0]
                value = next(v for v in values if v.upper() == top)
                others = sorted({v for v in values if v.upper() != top})
                if others:
                    review = "VERIFY AGAINST IMAGE - OCR reads differ: " + " | ".join(
                        others
                    )
                elif is_id:
                    review = (
                        "VERIFY AGAINST IMAGE - OCR ID values are never auto-verified"
                    )
                elif votes < 2:
                    review = (
                        "VERIFY AGAINST IMAGE - candidate found by one OCR read only"
                    )
                else:
                    review = (
                        f"VERIFY AGAINST IMAGE - {votes} of {len(reads)} OCR reads agree; "
                        "agreement is not proof of accuracy"
                    )
            rows.append(
                {"Field": field, "Value": value, "Page": number, "Review": review}
            )
    return rows


MIN_SCAN_DPI = 150

def effective_dpi(content):
    """Lowest effective DPI of the page images in a PDF, or None if unknown."""
    try:
        import fitz

        lowest = None
        with fitz.open(stream=content, filetype="pdf") as pdf:
            for page in pdf:
                for info in page.get_image_info():
                    width_in = (info["bbox"][2] - info["bbox"][0]) / 72
                    if width_in > 1 and info.get("width"):
                        dpi = info["width"] / width_in
                        lowest = dpi if lowest is None else min(lowest, dpi)
        return round(lowest) if lowest else None
    except Exception:
        return None


def analyse_document(filename: str, content: bytes, progress_callback=None) -> dict:
    """Full analysis of one document. Used by the dashboard scanner and the API/worker pipeline.

    Returns a dict with:
      row       - the scan report row (same columns the dashboard shows)
      details   - extraction rows tagged with the document name (PDFs only)
      text      - full extracted text (kept server-side for evidence-based Q&A)
      encrypted - True when the PDF is password-protected and was not read
    Invalid content raises; the caller records the failure against this document.
    """
    hh.check_signature(filename, content)
    if filename.lower().endswith(".pdf") and hh.pdf_is_encrypted(content):
        return {
            "row": {
                "Document": filename,
                "Scan status": "Needs review - encrypted or password-protected PDF; not processed",
                "Document type": "Unknown / review",
                "Data classification": "Not scanned",
                "OCR status": "Not run (encrypted)",
                "YOLO results": "Not applicable",
                "OCR character count": 0,
            },
            "details": [],
            "text": "",
            "encrypted": True,
        }

    text, ocr_status = extract_document_text(filename, content, progress_callback=progress_callback)
    doc_type, confidence = classify_document_text(text)
    signature_status = "Not checked"
    details: list[dict] = []
    if Path(filename).suffix.lower() == ".pdf":
        signature_status, extracted = check_signatures(content, text)
        if is_stamp_paper(text):
            doc_type, confidence = "Stamp Paper / e-Stamp", 0.95
            extracted = vote_stamp_fields(content, text, ocr_status) + extracted
        elif doc_type == "Security / Hypothecation":
            extracted = extract_hypothecation_fields(text) + extracted
        elif doc_type == "Sanction Letter":
            extracted = extract_sanction_letter_fields(text) + extracted
        elif doc_type == "Legal / Agreement":
            extracted = extract_agreement_fields(text) + extracted
        elif doc_type == "Repayment / Servicing":
            extracted = extract_repayment_schedule_fields(text) + extracted

        # Core-loan extractors run for every non-stamp PDF, whatever the classifier says.
        if not is_stamp_paper(text):
            core_rows = extract_core_loan_fields(text, source_label=doc_type or "unclassified PDF")
            extracted = _merge_core_rows(extracted, core_rows)

        for row in extracted:
            row_method = str(row.get("Method", ""))
            if not re.search(
                r"signature|execution|ink|stamp|vector|raster|scanned",
                str(row.get("Field", "")),
                re.IGNORECASE,
            ):
                row["Method"] = f"{row_method}; text source: {ocr_status}"
        details = [{"Document": filename, **row} for row in extracted]

    # Judge OCR quality by everyday-word share, so garbage is not "Scanned".
    ocr_was_used = ocr_status.startswith("PDF text + OCR") or ocr_status.startswith("Image OCR")
    quality = ocr_quality(text)
    dpi = effective_dpi(content) if Path(filename).suffix.lower() == ".pdf" else None
    if not text.strip() or ocr_status.startswith("OCR FAILED"):
        scan_status = "Needs review"
    elif ocr_status.startswith("Partial OCR"):
        scan_status = "Needs review - partial OCR; check pages listed in OCR status"
    elif ocr_status.startswith("OCR completed with engine fallback warnings"):
        scan_status = "Needs review - OCR engine fallback/error reported; verify extracted text"
    elif ocr_was_used and quality < MIN_OCR_QUALITY:
        scan_status = f"Needs review - OCR text is unreadable (quality {quality:.2f})"
    elif dpi is not None and dpi < MIN_SCAN_DPI:
        scan_status = f"Needs review - low source scan resolution (about {dpi} DPI)"
    else:
        scan_status = "Scanned"
    if dpi is not None and dpi < MIN_SCAN_DPI:
        scan_status += (
            f"; source scan is about {dpi} DPI. Rescan original pages at "
            "300 DPI (preferably 300–400 DPI); software upscaling cannot "
            "recover detail missing from the original scan"
        )

    row = {
        "Document": filename,
        "Scan status": scan_status,
        "Document type": doc_type,
        "Keyword score": confidence,
        "Data classification": classify_sensitive_data(text),
        "Signature status": signature_status,
        "OCR status": ocr_status,
        "OCR character count": len(text.replace("\f", "").strip()),
        "YOLO results": run_yolo_detection(filename, content),
        "Extracted text preview": re.sub(r"\s+", " ", text)[:1000],
    }
    return {"row": row, "details": details, "text": text, "encrypted": False}
