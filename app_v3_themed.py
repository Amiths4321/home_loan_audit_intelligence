# HeronIDP enterprise UI revision
# Based on the supplied application source; business workflows retained.
import base64
import hashlib
import json
import logging
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unicodedata
import zipfile
from collections import Counter
from datetime import UTC
from io import BytesIO
from pathlib import Path
from urllib.parse import urlencode

import pandas as pd
import redis
import requests
import streamlit as st
import streamlit.components.v1 as components

import heron_hardening as hh
from src.documents.extraction import (
    analyse_document,
    AGREEMENT_FIELDS,
    COMMON_WORDS,
    DEFAULT_TESSERACT_PATHS,
    DOCUMENT_KEYWORDS,
    EXECUTION_PATTERN,
    HYPOTHECATION_FIELDS,
    IMAGE_EXTENSIONS,
    MAX_PDF_PAGES,
    MIN_OCR_QUALITY,
    OCR_ENGINE,
    STAMP_FIELDS,
    STAMP_PATTERN,
    TITLE_RULES,
    _AMOUNT_PATTERNS,
    _AMT,
    _BORROWER_LABEL,
    _BORROWER_PATTERNS,
    _CAPACITY,
    _CELL_SPLIT,
    _COBORROWER_LABEL,
    _COBORROWER_PATTERNS,
    _EMI_LABEL,
    _EMI_PATTERNS,
    _LB,
    _NAME,
    _NAME_STOP,
    _NAME_TAIL_CUT,
    _PADDLE_OCR_ENGINE,
    _PADDLE_OCR_INIT_ERROR,
    _PADDLE_OCR_RUNTIME_ERROR,
    _RATE_PATTERNS,
    _RATE_VAL,
    _ROLE_BORROWER,
    _ROLE_COBORROWER,
    _SCHEMA_READY,
    _SEP,
    _TENURE_PATTERNS,
    _TEN_VAL,
    _TOK,
    _apply_line_aware_names,
    _capacity,
    _clean_evidence_snippet,
    _configure_tesseract,
    _core_clean,
    _evidence_for_extracted_rows,
    _first_valid_match,
    _get_paddle_ocr_engine,
    _join_pages,
    _line_aware_names,
    _merge_core_rows,
    _name_from_cell,
    _normalise_pages,
    _ocr_scanned_page,
    _ocr_scanned_page_paddle,
    _paddle_result_to_text,
    _parse_money,
    _parse_rate,
    _parse_tenure_months,
    _production_runtime,
    _stamp_ocr_variants,
    _workflow_db,
    _workflow_db_url,
    check_signatures,
    classify_document_text,
    classify_sensitive_data,
    count_real_words,
    extract_agreement_fields,
    extract_core_loan_fields,
    extract_document_text,
    extract_hypothecation_fields,
    extract_repayment_schedule_fields,
    extract_sanction_letter_fields,
    find_tesseract_executable,
    is_stamp_paper,
    ocr_quality,
    run_yolo_detection,
    vote_stamp_fields,
    MIN_SCAN_DPI,
    effective_dpi,
)
import heron_pg

try:
    from heron_theme import THEME_CSS
except ImportError:
    THEME_CSS = ""

st.set_page_config(layout="wide", initial_sidebar_state="expanded")
logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

APP_CSS = """
<style>
:root { --heron-olive:#303f1f; --heron-olive-2:#44552d; --heron-paper:#fbfaf8; --heron-line:#e8e5df; --heron-muted:#77756f; }
html, body, [data-testid="stAppViewContainer"] { background:var(--heron-paper); color:#242520; }
[data-testid="stHeader"] { background:transparent; }
.block-container { max-width:1480px; padding:1.15rem 2.5rem 3rem; }
[data-testid="stSidebar"] { background:#fff; border-right:1px solid var(--heron-line); min-width:245px; }
[data-testid="stSidebar"] > div:first-child { padding-top:1.15rem; }
[data-testid="stSidebar"] [data-testid="stMarkdownContainer"] p { margin-bottom:.35rem; }
[data-testid="stSidebar"] .stButton button { text-align:left; border:0; background:transparent; color:#373832; border-radius:10px; padding:.55rem .75rem; }
[data-testid="stSidebar"] .stButton button:hover { background:#f3f1ec; border:0; color:var(--heron-olive); }
[data-testid="stSidebar"] [data-testid="stVerticalBlock"] { gap:.25rem; }
.heron-topbar { display:flex; align-items:center; gap:1rem; border-bottom:1px solid var(--heron-line); padding:.25rem 0 1rem; margin-bottom:2rem; }
.heron-brand { display:flex; align-items:center; gap:.55rem; font-weight:750; color:var(--heron-olive); font-size:1.1rem; }
.heron-mark { display:inline-flex; align-items:center; justify-content:center; width:32px; height:32px; border-radius:10px; background:var(--heron-olive); color:white; font-weight:800; }
.heron-nav-label { color:#696961; font-size:.95rem; }
.heron-system { margin-left:auto; font-size:.8rem; color:#6f7764; }
.heron-hero { max-width:1120px; margin:0 auto 1.35rem; }
.heron-eyebrow { font-size:.75rem; letter-spacing:.13em; font-weight:750; color:#8a735e; margin-bottom:.55rem; }
.heron-hero h1 { font-size:clamp(2rem,3.5vw,3rem); line-height:1.13; letter-spacing:-.035em; font-weight:760; margin:0 0 .55rem; color:#242520; }
.heron-hero p { color:var(--heron-muted); font-size:1rem; margin:0; }
.heron-upload-label { max-width:1120px; margin:1.7rem auto .5rem; font-weight:650; color:#4d4d46; }
[data-testid="stFileUploader"] { max-width:1120px; margin:0 auto 1rem; background:#fff; border:1px solid var(--heron-line); border-radius:18px; padding:1rem 1.1rem; box-shadow:0 5px 20px rgba(35,35,25,.035); }
[data-testid="stFileUploader"] section { border:1px dashed #d7d1c7; background:#faf9f6; border-radius:12px; }
[data-testid="stFileUploader"] small { color:#77756f; }
[data-testid="stButton"] button[kind="primary"], .stButton button[kind="primary"] { background:var(--heron-olive); border:1px solid var(--heron-olive); color:#fff; border-radius:12px; min-height:2.6rem; padding:.55rem 1rem; }
[data-testid="stButton"] button[kind="primary"]:hover { background:var(--heron-olive-2); border-color:var(--heron-olive-2); }
[data-testid="stDataFrame"] { border:1px solid var(--heron-line); border-radius:12px; overflow:hidden; }
[data-testid="stMetric"] { background:#fff; border:1px solid var(--heron-line); border-radius:14px; padding:1rem; }
[data-testid="stExpander"] { border:1px solid var(--heron-line); border-radius:12px; background:#fff; }
.heron-section-title { font-size:.78rem; font-weight:750; letter-spacing:.08em; color:#77756f; margin:1.5rem 0 .65rem; }
.heron-card { border:1px solid var(--heron-line); background:white; border-radius:16px; padding:1rem; min-height:100px; }
.heron-card-icon { width:36px; height:36px; display:flex; align-items:center; justify-content:center; border-radius:10px; background:#f1ede6; color:#675744; font-size:1.1rem; margin-bottom:.7rem; }
.heron-card-title { font-weight:700; color:#292a25; margin-bottom:.25rem; }
.heron-card-desc { font-size:.82rem; color:#77756f; }

/* Interactive task workspace */
.heron-workspace { display:grid; grid-template-columns:minmax(0,1.55fr) minmax(280px,1fr); gap:1rem; margin:1rem 0 1.6rem; align-items:stretch; }
.heron-workspace-panel { background:#fff; border:1px solid var(--heron-line); border-radius:18px; padding:1.2rem; min-height:310px; }
.heron-workspace-kicker { font-size:.72rem; font-weight:750; letter-spacing:.12em; color:#89857b; margin-bottom:.5rem; }
.heron-workspace-title { font-size:1.22rem; font-weight:750; color:#262720; margin-bottom:.35rem; }
.heron-workspace-help { color:#77756f; font-size:.9rem; margin-bottom:1rem; }
.heron-file-placeholder { border:1px dashed #d5d1c8; background:#faf9f6; border-radius:14px; padding:1.35rem; text-align:center; color:#77756f; margin:.5rem 0; }
.heron-task-chip { display:inline-block; background:#f0f1e9; color:#394725; border-radius:20px; padding:.3rem .7rem; font-size:.78rem; font-weight:700; margin-bottom:.7rem; }
.heron-workspace-action { border-top:1px solid #efede8; padding-top:1rem; margin-top:1rem; }
@media (max-width:900px) { .heron-workspace { grid-template-columns:1fr; } }
/* The dashboard tiles are real Streamlit buttons, styled as full-card actions. */
.st-key-heron_doc_card_loan button, .st-key-heron_doc_card_bank button,
.st-key-heron_doc_card_kyc button, .st-key-heron_doc_card_sanction button,
.st-key-heron_doc_card_property button, .st-key-heron_tool_card_scan button,
.st-key-heron_tool_card_extract button, .st-key-heron_tool_card_signatures button,
.st-key-heron_tool_card_reports button {
  width:100%; min-height:112px; height:auto; text-align:left; white-space:pre-wrap;
  display:flex; align-items:flex-start; justify-content:flex-start;
  padding:1rem; border:1px solid var(--heron-line); border-radius:16px;
  background:#fff; color:#292a25; box-shadow:0 2px 7px rgba(35,35,25,.025);
}
.st-key-heron_doc_card_loan button:hover, .st-key-heron_doc_card_bank button:hover,
.st-key-heron_doc_card_kyc button:hover, .st-key-heron_doc_card_sanction button:hover,
.st-key-heron_doc_card_property button:hover, .st-key-heron_tool_card_scan button:hover,
.st-key-heron_tool_card_extract button:hover, .st-key-heron_tool_card_signatures button:hover,
.st-key-heron_tool_card_reports button:hover {
  border-color:#b8b4a9; background:#f7f5f0; color:var(--heron-olive);
}
.st-key-heron_doc_card_loan button p, .st-key-heron_doc_card_bank button p,
.st-key-heron_doc_card_kyc button p, .st-key-heron_doc_card_sanction button p,
.st-key-heron_doc_card_property button p, .st-key-heron_tool_card_scan button p,
.st-key-heron_tool_card_extract button p, .st-key-heron_tool_card_signatures button p,
.st-key-heron_tool_card_reports button p { margin:0; }
@media (max-width:900px) { .block-container{padding:1rem 1rem 2rem;} .heron-hero h1{font-size:2rem;} }
/* Header controls are placed in normal Streamlit columns, not over the toolbar. */
.st-key-keycloak_signout button { white-space:nowrap; border-radius:10px; min-height:2.4rem; }
.heron-header-signout { display:flex; align-items:center; justify-content:flex-end; height:100%; padding-top:.25rem; }
[data-testid="stSidebar"] { width:260px !important; min-width:260px !important; }
[data-testid="stSidebar"] .heron-brand { flex-wrap:nowrap; white-space:nowrap; gap:.65rem; margin:0 0 .35rem; }
[data-testid="stSidebar"] .heron-mark { flex:0 0 32px; }
[data-testid="stSidebar"] .heron-brand > span:last-child { display:inline-block; white-space:nowrap; line-height:1.2; }
[data-testid="stSidebar"] [data-testid="stCaptionContainer"] { margin-top:0; }
[data-testid="stSidebar"] [data-testid="stExpander"] summary { font-weight:600; color:#393b32; }
[data-testid="stSidebar"] [data-testid="stExpander"] details { border-color:#ece9e2; }
[data-testid="stSidebar"] [data-testid="stExpander"] .stButton button { padding:.42rem .65rem; font-size:.9rem; }
.heron-topbar { margin-bottom:1.6rem; padding:.35rem 0 1rem; }
.heron-topbar .heron-system { white-space:nowrap; }
[data-testid="stFileUploader"] { margin-top:.4rem; }
@media (max-width:700px) { [data-testid="stSidebar"] { min-width:unset !important; width:unset !important; } .heron-topbar { gap:.5rem; flex-wrap:wrap; } .heron-system { display:none; } }
</style>
"""
# Project modules (used by the loan-master validation / audit steps).
# Optional: a missing module must not stop document scanning from working.
try:
    from src.audit_engine.rule_engine import run_batch_audit  # noqa: F401
    from src.ingestion.batch_validator import validate_loan_batch  # noqa: F401
except ImportError as _import_exc:
    logger.warning("Audit modules unavailable: %s", _import_exc)


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
# HERONIDP_DEV_MODE=1 bypasses Keycloak only for local Streamlit development.
# The FastAPI API remains independently protected.
AUTH_BASE = os.environ.get(
    "HERON_AUTH_BASE", "http://localhost:8081/realms/heronidp/protocol/openid-connect"
)
API_BASE = os.environ.get("HERON_API_BASE", "http://localhost:8001")
REDIRECT_URI = os.environ.get("HERON_REDIRECT_URI", "http://localhost:8503/")
DEV_MODE = os.environ.get("HERONIDP_DEV_MODE", "").strip() == "1"
DEMO_ALL_CASES_USER = (
    os.environ.get("HERONIDP_DEMO_ALL_CASES_USER", "").strip().casefold()
)
DEMO_ALLOW_ALL_CASES = (
    os.environ.get("HERONIDP_DEMO_ALLOW_ALL_CASES", "").strip() == "1"
)
PKCE_TTL_SECONDS = 600

MAX_ZIP_BYTES = 100 * 1024 * 1024
MAX_UNPACKED_BYTES = 500 * 1024 * 1024
MAX_ZIP_FILES = 200
SUPPORTED_DOCUMENTS = {".pdf", ".docx", ".txt", ".xlsx", ".csv"} | IMAGE_EXTENSIONS


# Checked in order. Deed titles come first: a hypothecation deed also mentions
# a "sanction letter", but only in the body. Only the first 600 characters are
# searched for these titles.


# ---------------------------------------------------------------------------
# Agreement / hypothecation field extraction and signature check
# ---------------------------------------------------------------------------
# (field name, pattern). Group 1 is the value. Patterns follow common Indian
# loan agreement wording; other layouts need their own patterns.

# Composite hypothecation deed (e.g. Axis Bank cash-credit deeds).


# Matched page by page. OCR can misread characters, so verify every value.
















# Broader patterns for retail / Indian home-loan agreements. These supplement
# the legacy corporate-loan patterns above and deliberately capture nearby text
# for review rather than treating one exact phrase as the only valid format.
HOME_LOAN_FIELDS = [
    (
        "Home loan: Borrower",
        r"(?:Borrower|Primary Borrower|Name of Borrower)\s*[:\-]?\s*((?:Mr\.?|Mrs\.?|Ms\.?|Shri|Smt\.?\s*)?[A-Z][A-Za-z.' -]{2,90})",
    ),
    (
        "Home loan: Co-borrower",
        r"(?:Co[- ]Borrower|Co Borrower)\s*[:\-]?\s*((?:Mr\.?|Mrs\.?|Ms\.?|Shri|Smt\.?\s*)?[A-Z][A-Za-z.' -]{2,90})",
    ),
    (
        "Home loan: Lender",
        r"(?:Lender|Housing Finance Company|Bank)\s*[:\-]?\s*([A-Z][A-Za-z0-9&.,'() -]{2,110}?(?:Bank|Finance|Financial|Housing|Limited|Ltd\.?|HFC))(?=\s*(?:\n|,|;|\.|$))",
    ),
    (
        "Home loan: Agreement / loan account number",
        r"(?:Agreement\s*(?:/|or)?\s*Loan Account No\.?|Loan Account Number|Agreement Number|Loan A/?C No\.?)\s*[:\-]?\s*([A-Z0-9][A-Z0-9/._-]{4,55})",
    ),
    (
        "Home loan: Agreement date and place",
        r"(?:Execution date\s*/\s*place|Date\s*&\s*Place of Execution|executed at|made at)\s*[:\-]?\s*([A-Za-z0-9 ,./-]{5,100}(?:19|20)\d{2})",
    ),
    (
        "Home loan: Sanctioned loan amount",
        r"(?:Sanctioned Loan Amount|Loan Amount|Facility Amount|Amount of Loan|sanctioned amount)\s*[:\-]?\s*((?:₹|Rs\.?|INR)?\s*[\d,]+(?:\.\d{1,2})?(?:\s*(?:/-|only))?)",
    ),
    (
        "Home loan: Amount in words",
        r"(?:Rupees|Amount in words)\s*[:\-]?\s*([A-Za-z ,'-]{10,180}(?:Only|only))",
    ),
    (
        "Home loan: Interest rate",
        r"(?:Effective Rate of Interest|Rate of Interest|Interest Rate|ROI)\s*[:\-]?\s*([\d.]+\s*%\s*(?:p\.?a\.?|per annum|floating|fixed|)?(?:[^.;\n]{0,50})?)",
    ),
    (
        "Home loan: Benchmark and spread",
        r"(?:benchmark|Repo Rate|External Benchmark)[^.;\n]{0,100}?(?:spread|margin)\s*[:=]?\s*([\d.]+\s*%?[^.;\n]{0,60})",
    ),
    (
        "Home loan: EMI",
        r"(?:EMI|Monthly Instalment|Monthly Installment)\s*[:\-]?\s*((?:₹|Rs\.?|INR)?\s*[\d,]+(?:\.\d{1,2})?)",
    ),
    (
        "Home loan: Tenure",
        r"(?:loan tenure|tenure|repayment period)\s*[:\-]?\s*(\d{1,3}\s*(?:months?|years?))",
    ),
    (
        "Home loan: EMI start date",
        r"(?:EMI start date|first EMI date|commencement of repayment|repayment commencement date)\s*[:\-]?\s*(\d{1,2}[ ./-][A-Za-z0-9]{3,9}[ ./-]\d{4}|\d{1,2}[./-]\d{1,2}[./-]\d{4})",
    ),
    (
        "Home loan: Property address",
        r"(?:Property Address|Schedule of Property|Property Description|secured property)\s*[:\-]?\s*([A-Za-z0-9,./()# -]{15,300})",
    ),
    (
        "Home loan: CTS / survey number",
        r"(?:CTS|Survey|Gat|Khasra)\s*(?:No\.?|Number)?\s*[:\-]?\s*([A-Z0-9/.-]{2,45})",
    ),
    (
        "Home loan: Guarantor",
        r"(?:Guarantor|Guarantors)\s*[:\-]?\s*([A-Z][A-Za-z.' -]{2,100}|Not Applicable|N/?A)",
    ),
    (
        "Home loan: Penal / liquidated damages",
        r"(?:Penal Charges|Penal Charge|Late Payment Charges|Liquidated Damages)\s*[:\-]?\s*([^.;\n]{3,150})",
    ),
    (
        "Home loan: Repayment terms",
        r"(?:Repayment Terms|Repayment Schedule|repayable by|repay the loan)\s*[:\-]?\s*([^.;\n]{10,240})",
    ),
    (
        "Home loan: Board resolution",
        r"(?:Board Resolution|resolution of the Board)[^.;\n]{0,80}?(\d{1,2}[ ./-][A-Za-z0-9]{3,9}[ ./-]\d{4}|\d{1,2}[./-]\d{1,2}[./-]\d{4})",
    ),
    (
        "Home loan: Witness",
        r"(?:Witness\s*(?:1|I)?|Witness Name)\s*[:\-]?\s*((?:Mr\.?|Mrs\.?|Ms\.?|Shri|Smt\.?\s*)?[A-Z][A-Za-z.' -]{2,90})",
    ),
    (
        "Home loan: Lender signatory",
        r"(?:Authorized Signatory|Authorised Signatory|Lender Signatory|For and on behalf of the Lender)\s*[:\-]?\s*((?:Mr\.?|Mrs\.?|Ms\.?|Shri|Smt\.?\s*)?[A-Z][A-Za-z.' -]{2,90})",
    ),
]






# ---------------------------------------------------------------------------
# Canonical core-loan fields: shared parsing, aliases and extraction
# ---------------------------------------------------------------------------
_CORE_FIELDS = [
    "Borrower name",
    "Co-borrower name",
    "Loan amount",
    "Interest rate / ROI",
    "Loan tenure",
    "EMI",
]
# Exact (case-insensitive) extraction labels that map to each canonical field.
_CORE_FIELD_ALIASES = {
    "Borrower name": ("borrower name", "borrower", "home loan: borrower"),
    "Co-borrower name": ("co-borrower name", "co-borrower", "home loan: co-borrower"),
    "Loan amount": ("loan amount", "home loan: sanctioned loan amount"),
    "Interest rate / ROI": ("interest rate / roi", "home loan: interest rate"),
    "Loan tenure": ("loan tenure", "home loan: tenure"),
    "EMI": ("emi", "home loan: emi"),
}
_CORE_ALIAS_LOOKUP = {a: c for c, als in _CORE_FIELD_ALIASES.items() for a in als}
_CORE_TOLERANCE = {"EMI": 1.0}  # INR; EMIs are rounded differently between documents


def canonical_field_of(label):
    """Exact (not substring) mapping of an extraction label to a canonical field."""
    return _CORE_ALIAS_LOOKUP.get(
        re.sub(r"\s+", " ", str(label or "")).strip().casefold()
    )










def _canon_name(value, field):
    text = str(value)
    if field == "Co-borrower name":
        text = re.sub(
            r"^\s*co[- ]?\s*(?:borrower|applicant)(?:\s+name)?\s*[:\-]?\s*",
            "",
            text,
            flags=re.IGNORECASE,
        )
    else:  # a following co-borrower label/name must never become part of the borrower
        text = re.split(
            r"\bco[- ]?\s*(?:borrower|applicant)\b",
            text,
            maxsplit=1,
            flags=re.IGNORECASE,
        )[0]
    text = text.split("(")[0]
    text = re.sub(
        r"\b(?:mr|mrs|ms|miss|shri|smt|sri|dr)\b\.?", " ", text, flags=re.IGNORECASE
    )
    text = re.sub(r"[^a-z\s]", " ", text.casefold())
    return " ".join(text.split()) or None


def _core_canonical(field, value):
    value = _core_clean(value)
    if value is None:
        return None
    if field in ("Loan amount", "EMI"):
        return _parse_money(value)
    if field == "Interest rate / ROI":
        return _parse_rate(value)
    if field == "Loan tenure":
        return _parse_tenure_months(value)
    return _canon_name(value, field)


def _format_core(field, canon):
    if field in ("Loan amount", "EMI"):
        return (
            f"INR {canon:,.0f}"
            if abs(canon - round(canon)) < 0.005
            else f"INR {canon:,.2f}"
        )
    if field == "Interest rate / ROI":
        return f"{canon:.2f}%"
    if field == "Loan tenure":
        return f"{canon:g} months"
    return str(canon).title()







# ---------------------------------------------------------------------------
# Line-aware borrower / co-borrower extraction
# ---------------------------------------------------------------------------
# Names are read from ONE line (or one table cell) at a time. A capitalised word on the
# next line, a neighbouring column or a following label can therefore never be absorbed
# into a name, and capitalisation alone is never treated as evidence of a role.
# A capacity cell is "<qualifier> borrower/applicant". A bare "Co-borrower" on the next
# line is the next row's role label, not a capacity.






















# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def redirect(url):
    """Redirect the browser to `url`, with a clickable fallback."""
    st.markdown(
        f'<meta http-equiv="refresh" content="0;url={url}">',
        unsafe_allow_html=True,
    )
    st.link_button("Continue", url)
    st.stop()


@st.cache_resource
def get_pkce_redis():
    # Set PKCE_REDIS_URL in the environment, or configure it in Streamlit secrets.
    redis_url = os.getenv("PKCE_REDIS_URL") or st.secrets["redis"]["url"]
    client = redis.Redis.from_url(redis_url, decode_responses=True)
    client.ping()  # Fail early if Redis is unavailable.
    return client


def save_pending_pkce(redis_client, state, transaction):
    redis_client.set(
        f"pkce:{state}",
        json.dumps(transaction),
        ex=PKCE_TTL_SECONDS,
    )


def take_pending_pkce(redis_client, state):
    # GETDEL atomically reads and removes the transaction; requires Redis 6.2+.
    value = redis_client.getdel(f"pkce:{state}")
    return json.loads(value) if value else None


def handle_keycloak_callback(client_id, client_secret, pending):
    """Exchange the authorization code for tokens, if a callback is present."""
    code = st.query_params.get("code")
    state = st.query_params.get("state")
    if not (code and state):
        return

    # A callback must never reuse credentials from an earlier login attempt.
    st.session_state.pop("api_access_token", None)
    st.session_state.pop("keycloak_id_token", None)
    transaction = take_pending_pkce(pending, state)

    # Remove OAuth parameters from the visible URL.
    st.query_params.clear()

    if not transaction:
        st.error("OAuth state was not found. Please start login again.")
        st.stop()

    if time.time() - transaction["created"] > PKCE_TTL_SECONDS:
        st.error("Login expired. Please start login again.")
        st.stop()

    browser_secret = st.context.cookies.get(f"heron_login_{state}", "")
    expected_binding = transaction.get("binding", "")
    actual_binding = hashlib.sha256(browser_secret.encode()).hexdigest()
    binding_match = secrets.compare_digest(actual_binding, expected_binding)
    logger.warning(
        "PKCE binding check: cookie_present=%s redis_binding_present=%s binding_match=%s",
        bool(browser_secret),
        bool(expected_binding),
        binding_match,
    )

    if not binding_match:
        st.error(
            "This sign-in was not started in this browser. Please start login again."
        )
        st.stop()

    try:
        token_response = requests.post(
            f"{AUTH_BASE}/token",
            data={
                "grant_type": "authorization_code",
                "client_id": client_id,
                "client_secret": client_secret,
                "code": code,
                "redirect_uri": REDIRECT_URI,
                "code_verifier": transaction["verifier"],
            },
            timeout=15,
        )
        token_response.raise_for_status()
        token_data = token_response.json()

        access_token = token_data.get("access_token")
        if not access_token:
            raise ValueError("Token response did not contain an access token")

        # Tokens stay server-side, not in the browser URL or UI.
        st.session_state["api_access_token"] = access_token
        if token_data.get("id_token"):
            st.session_state["keycloak_id_token"] = token_data["id_token"]
    except Exception as exc:
        st.session_state.pop("api_access_token", None)
        st.session_state.pop("keycloak_id_token", None)
        response = locals().get("token_response")
        status = getattr(response, "status_code", None)
        oauth_error = ""
        oauth_description = ""
        if response is not None:
            try:
                error_data = response.json()
                oauth_error = str(error_data.get("error", ""))[:100]
                oauth_description = str(error_data.get("error_description", ""))[:240]
            except (ValueError, AttributeError):
                pass
        logger.warning(
            "Login callback failed: exception=%s http_status=%s oauth_error=%s oauth_description=%s",
            type(exc).__name__,
            status,
            oauth_error,
            oauth_description,
        )
        st.error("Login expired or invalid. Please sign in again.")
        st.stop()


def start_keycloak_login(client_id, pending):
    """Create a PKCE transaction and redirect to Keycloak."""
    verifier = secrets.token_urlsafe(48)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
        .rstrip(b"=")
        .decode("ascii")
    )
    state = secrets.token_urlsafe(32)
    now = time.time()
    browser_secret = secrets.token_urlsafe(32)

    save_pending_pkce(
        pending,
        state,
        {
            "verifier": verifier,
            "created": now,
            "binding": hashlib.sha256(browser_secret.encode()).hexdigest(),
        },
    )

    auth_url = f"{AUTH_BASE}/auth?" + urlencode(
        {
            "client_id": client_id,
            "response_type": "code",
            "scope": "openid profile email",
            "prompt": "login",
            "redirect_uri": REDIRECT_URI,
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
    )

    secure = "; Secure" if REDIRECT_URI.startswith("https://") else ""
    cookie_name = f"heron_login_{state}"
    cookie = (
        f"{cookie_name}={browser_secret}; Path=/; "
        f"Max-Age={PKCE_TTL_SECONDS}; SameSite=Lax{secure}"
    )

    components.html(
        "<script>"
        f"const cookie = {json.dumps(cookie)};"
        f"const cookieName = {json.dumps(cookie_name)};"
        "try {"
        "  window.parent.document.cookie = cookie;"
        "  const saved = window.parent.document.cookie.split('; ').some("
        "    item => item.startsWith(cookieName + '=')"
        "  );"
        "  document.body.innerText = saved"
        "    ? 'Secure login cookie set.'"
        "    : 'Secure login cookie could not be verified.';"
        "} catch (e) {"
        "  document.body.innerText = 'Could not set login cookie: ' + e.name;"
        "}"
        "</script>",
        height=60,
    )

    st.info("Click below to continue to Keycloak.")
    st.link_button("Continue to Keycloak", auth_url, type="primary")
    st.stop()

    components.html(
        "<script>"
        f"const cookie = {json.dumps(cookie)};"
        f"const cookieName = {json.dumps(cookie_name)};"
        "try {"
        "  window.parent.document.cookie = cookie;"
        "  const saved = window.parent.document.cookie.split('; ').some("
        "    item => item.startsWith(cookieName + '=')"
        "  );"
        "  document.body.innerText = saved"
        "    ? 'Secure login cookie set.'"
        "    : 'Secure login cookie could not be verified.';"
        "} catch (e) {"
        "  document.body.innerText = 'Could not set login cookie: ' + e.name;"
        "}"
        "</script>",
        height=60,
    )

    st.info("Click below to continue to Keycloak.")
    st.link_button("Continue to Keycloak", auth_url, type="primary")
    st.stop()


def _idle_timeout_seconds() -> int:
    """Minutes from HERON_IDLE_TIMEOUT_MINUTES (default 30 in production, else off)."""
    from config.settings import get_settings

    raw = os.environ.get("HERON_IDLE_TIMEOUT_MINUTES", "").strip()
    try:
        minutes = int(raw) if raw else (30 if get_settings().environment == "production" else 0)
    except ValueError:
        minutes = 30
    return max(minutes, 0) * 60


def authenticate():
    """Return (access_token, user). Stops the script if not authenticated."""
    st.session_state.setdefault("api_access_token", None)
    st.session_state.setdefault("keycloak_id_token", None)
    if DEV_MODE:
        st.warning(
            "LOCAL DEVELOPMENT MODE — Keycloak login is bypassed for this "
            "Streamlit session. Do not enable this mode in production."
        )
        return None, {"username": "local-development"}

    client_id = st.secrets["auth"]["client_id"]
    client_secret = st.secrets["auth"]["client_secret"]
    pending = get_pkce_redis()

    handle_keycloak_callback(client_id, client_secret, pending)

    if not st.session_state.get("api_access_token"):
        st.title("HERONIDP SECURE LOGIN")
        st.write("SIGN-IN")
        if st.button("LOGIN", type="primary"):
            start_keycloak_login(client_id, pending)
        st.stop()

        # Server-side idle timeout: borrower documents live in this session, so a
    # stale session is wiped rather than silently resumed.
    idle_limit = _idle_timeout_seconds()
    if idle_limit:
        import time as _time

        now = _time.time()
        last = st.session_state.get("_heron_last_activity")
        if last and now - last > idle_limit:
            st.session_state.clear()
            st.error("You were signed out after a period of inactivity.")
            st.stop()
        st.session_state["_heron_last_activity"] = now

    # Validate the access token through the protected API.
    access_token = st.session_state["api_access_token"]

    try:
        me_response = requests.get(
            f"{API_BASE}/api/v1/me",
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=10,
        )
        if me_response.status_code == 401:
            st.session_state.pop("api_access_token", None)
            st.error("Your session expired. Please sign in again.")
            st.stop()

        me_response.raise_for_status()
        user = me_response.json()

        if not isinstance(user, dict) or not user:
            raise ValueError("API returned an invalid user identity.")

    except Exception:
        logger.exception("API authentication failed")
        st.error("Could not authenticate with the HeronIDP API.")
        st.stop()
        return None, None

    return access_token, user


def render_signout_button():
    """Render sign-out and clear the browser-binding cookie."""
    if DEV_MODE:
        return

    if st.button("Sign Out", key="keycloak_signout", type="secondary"):
        client_id = st.secrets["auth"]["client_id"]
        id_token_hint = st.session_state.get("keycloak_id_token")

        st.session_state.pop("api_access_token", None)
        st.session_state.pop("keycloak_id_token", None)

        secure = "; Secure" if REDIRECT_URI.startswith("https://") else ""

        components.html(
            "<script>"
            "const sec = " + json.dumps(secure) + ";"
            "window.parent.document.cookie.split('; ').forEach(c => {"
            "  const n = c.split('=')[0];"
            "  if (n.startsWith('heron_login')) {"
            "    window.parent.document.cookie ="
            "      n + '=; Path=/; Max-Age=0; SameSite=Lax' + sec;"
            "  }"
            "});"
            "</script>",
            height=0,
        )

        logout_params = {
            "client_id": client_id,
            "post_logout_redirect_uri": REDIRECT_URI,
        }

        if id_token_hint:
            logout_params["id_token_hint"] = id_token_hint

        redirect(f"{AUTH_BASE}/logout?" + urlencode(logout_params))


# ---------------------------------------------------------------------------
# Hardware health checks
# ---------------------------------------------------------------------------
def check_hardware():
    """Return (status_class, status_label) for the top bar."""
    cpu_cores = os.cpu_count() or 0
    try:
        cpu_ok = cpu_cores > 0 and sum(range(10_000)) == 49_995_000
    except Exception:
        cpu_ok = False

    gpu_detected = False
    gpu_ok = False
    gpu_name = ""
    gpu_mode = ""

    # CUDA runtime test: synchronize and query memory to confirm the GPU works.
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.synchronize()
            gpu_name = torch.cuda.get_device_name(0)
            torch.cuda.mem_get_info(0)
            gpu_detected = True
            gpu_ok = True
            gpu_mode = "CUDA runtime verified"
    except Exception:
        gpu_ok = False

    # Driver-level detection only; does not prove inference works.
    if not gpu_detected:
        try:
            smi_path = shutil.which("nvidia-smi")
            if not smi_path:
                program_files = os.environ.get("ProgramFiles", r"C:\Program Files")
                candidate = (
                    Path(program_files)
                    / "NVIDIA Corporation"
                    / "NVSMI"
                    / "nvidia-smi.exe"
                )
                if candidate.exists():
                    smi_path = str(candidate)

            if smi_path:
                probe = subprocess.run(
                    [smi_path, "--query-gpu=name", "--format=csv,noheader"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                    check=False,
                )
                names = [
                    line.strip() for line in probe.stdout.splitlines() if line.strip()
                ]
                if probe.returncode == 0 and names:
                    gpu_detected = True
                    gpu_name = names[0]
                    gpu_mode = "NVIDIA driver detected; CUDA workload not verified"
        except (OSError, subprocess.SubprocessError):
            pass

    if cpu_ok and gpu_ok:
        return "system-ok", (
            f"CPU operational · {cpu_cores} cores · "
            f"GPU operational · {gpu_name} ({gpu_mode})"
        )
    if cpu_ok and gpu_detected:
        return "system-warn", (
            f"CPU operational · {cpu_cores} cores · "
            f"GPU detected · {gpu_name} (CUDA operation not verified)"
        )
    if cpu_ok:
        return "system-warn", f"CPU operational · {cpu_cores} cores · GPU not detected"
    return "system-down", "CPU execution health check failed"


# ---------------------------------------------------------------------------
# Styling
# ---------------------------------------------------------------------------
APP_CSS += """
<style>
.heron-workspace-panel { min-height:0 !important; height:auto !important; }
[data-testid="stSidebar"] [data-testid="stCaptionContainer"] { margin-top:.35rem !important; }
:root { --heron-olive:#303f1f; --heron-olive-2:#44552d; --heron-paper:#fbfaf8; --heron-line:#e8e5df; --heron-muted:#77756f; }
html, body, [data-testid="stAppViewContainer"] { background:var(--heron-paper); color:#242520; }
[data-testid="stHeader"] { background:transparent; }
.block-container { max-width:1480px; padding:1.15rem 2.5rem 3rem; }
[data-testid="stSidebar"] { background:#fff; border-right:1px solid var(--heron-line); min-width:245px; }
[data-testid="stSidebar"] > div:first-child { padding-top:1.15rem; }
[data-testid="stSidebar"] [data-testid="stMarkdownContainer"] p { margin-bottom:.35rem; }
[data-testid="stSidebar"] .stButton button { text-align:left; border:0; background:transparent; color:#373832; border-radius:10px; padding:.55rem .75rem; }
[data-testid="stSidebar"] .stButton button:hover { background:#f3f1ec; border:0; color:var(--heron-olive); }
[data-testid="stSidebar"] [data-testid="stVerticalBlock"] { gap:.25rem; }
.heron-topbar { display:flex; align-items:center; gap:1rem; border-bottom:1px solid var(--heron-line); padding:.25rem 0 1rem; margin-bottom:2rem; }
.heron-brand { display:flex; align-items:center; gap:.55rem; font-weight:750; color:var(--heron-olive); font-size:1.1rem; }
.heron-mark { display:inline-flex; align-items:center; justify-content:center; width:32px; height:32px; border-radius:10px; background:var(--heron-olive); color:white; font-weight:800; }
.heron-nav-label { color:#696961; font-size:.95rem; }
.heron-system { margin-left:auto; font-size:.8rem; color:#6f7764; }
.heron-hero { max-width:1120px; margin:0 auto 1.35rem; }
.heron-eyebrow { font-size:.75rem; letter-spacing:.13em; font-weight:750; color:#8a735e; margin-bottom:.55rem; }
.heron-hero h1 { font-size:clamp(2rem,3.5vw,3rem); line-height:1.13; letter-spacing:-.035em; font-weight:760; margin:0 0 .55rem; color:#242520; }
.heron-hero p { color:var(--heron-muted); font-size:1rem; margin:0; }
.heron-upload-label { max-width:1120px; margin:1.7rem auto .5rem; font-weight:650; color:#4d4d46; }
[data-testid="stFileUploader"] { max-width:1120px; margin:0 auto 1rem; background:#fff; border:1px solid var(--heron-line); border-radius:18px; padding:1rem 1.1rem; box-shadow:0 5px 20px rgba(35,35,25,.035); }
[data-testid="stFileUploader"] section { border:1px dashed #d7d1c7; background:#faf9f6; border-radius:12px; }
[data-testid="stFileUploader"] small { color:#77756f; }
[data-testid="stButton"] button[kind="primary"], .stButton button[kind="primary"] { background:var(--heron-olive); border:1px solid var(--heron-olive); color:#fff; border-radius:12px; min-height:2.6rem; padding:.55rem 1rem; }
[data-testid="stButton"] button[kind="primary"]:hover { background:var(--heron-olive-2); border-color:var(--heron-olive-2); }
[data-testid="stDataFrame"] { border:1px solid var(--heron-line); border-radius:12px; overflow:hidden; }
[data-testid="stMetric"] { background:#fff; border:1px solid var(--heron-line); border-radius:14px; padding:1rem; }
[data-testid="stExpander"] { border:1px solid var(--heron-line); border-radius:12px; background:#fff; }
.heron-section-title { font-size:.78rem; font-weight:750; letter-spacing:.08em; color:#77756f; margin:1.5rem 0 .65rem; }
.heron-card { border:1px solid var(--heron-line); background:white; border-radius:16px; padding:1rem; min-height:100px; }
.heron-card-icon { width:36px; height:36px; display:flex; align-items:center; justify-content:center; border-radius:10px; background:#f1ede6; color:#675744; font-size:1.1rem; margin-bottom:.7rem; }
.heron-card-title { font-weight:700; color:#292a25; margin-bottom:.25rem; }
.heron-card-desc { font-size:.82rem; color:#77756f; }
@media (max-width:900px) { .block-container{padding:1rem 1rem 2rem;} .heron-hero h1{font-size:2rem;} }
/* Header controls are placed in normal Streamlit columns, not over the toolbar. */
.st-key-keycloak_signout button { white-space:nowrap; border-radius:10px; min-height:2.4rem; }
.heron-header-signout { display:flex; align-items:center; justify-content:flex-end; height:100%; padding-top:.25rem; }
[data-testid="stSidebar"] { width:260px !important; min-width:260px !important; }
[data-testid="stSidebar"] .heron-brand { flex-wrap:nowrap; white-space:nowrap; gap:.65rem; margin:0 0 .35rem; }
[data-testid="stSidebar"] .heron-mark { flex:0 0 32px; }
[data-testid="stSidebar"] .heron-brand > span:last-child { display:inline-block; white-space:nowrap; line-height:1.2; }
[data-testid="stSidebar"] [data-testid="stCaptionContainer"] { margin-top:0; }
[data-testid="stSidebar"] [data-testid="stExpander"] summary { font-weight:600; color:#393b32; }
[data-testid="stSidebar"] [data-testid="stExpander"] details { border-color:#ece9e2; }
[data-testid="stSidebar"] [data-testid="stExpander"] .stButton button { padding:.42rem .65rem; font-size:.9rem; }
.heron-topbar { margin-bottom:1.6rem; padding:.35rem 0 1rem; }
.heron-topbar .heron-system { white-space:nowrap; }
[data-testid="stFileUploader"] { margin-top:.4rem; }
@media (max-width:700px) { [data-testid="stSidebar"] { min-width:unset !important; width:unset !important; } .heron-topbar { gap:.5rem; flex-wrap:wrap; } .heron-system { display:none; } }

/* Sidebar polish: reclaim Streamlit's tall empty header and align brand at the top. */
[data-testid="stSidebarHeader"] {
  height:2.35rem !important; min-height:2.35rem !important;
  padding:.15rem .65rem !important; margin:0 !important;
}
[data-testid="stSidebarHeader"] button {
  width:1.9rem !important; height:1.9rem !important;
  border-radius:9px !important; margin:0 !important;
}
[data-testid="stSidebarContent"] { padding-top:.35rem !important; }
[data-testid="stSidebar"] > div:first-child { padding-top:0 !important; }
[data-testid="stSidebar"] .heron-brand {
  align-items:center; gap:.6rem; font-size:1.08rem;
  margin:0 0 .15rem !important; padding:.25rem .15rem 0;
}
[data-testid="stSidebar"] .heron-mark {
  width:34px; height:34px; border-radius:11px;
  box-shadow:0 2px 5px rgba(48,63,31,.12);
}
[data-testid="stSidebar"] [data-testid="stCaptionContainer"] {
  padding-left:.15rem; margin-bottom:.7rem !important;
}
[data-testid="stSidebar"] hr {
  margin:.65rem 0 .8rem !important; border-color:#ece9e2 !important;
}
[data-testid="stSidebar"] [data-testid="stMarkdownContainer"] strong {
  display:block; font-size:.76rem; letter-spacing:.045em;
  text-transform:uppercase; color:#7a786f; margin:.35rem .15rem .4rem;
}
[data-testid="stSidebar"] .stButton button {
  min-height:2.35rem; padding:.48rem .7rem !important;
  font-size:.91rem; font-weight:500; transition:background .15s ease;
}
[data-testid="stSidebar"] [data-testid="stExpander"] {
  border-radius:11px !important; margin-bottom:.2rem;
}
[data-testid="stSidebar"] [data-testid="stExpander"] summary {
  padding:.55rem .75rem !important; font-size:.9rem;
}
[data-testid="stSidebar"] [data-testid="stExpander"] .stButton button {
  min-height:2.1rem; border-radius:8px; font-size:.86rem;
}

</style>
"""


# ---------------------------------------------------------------------------
APP_CSS += """
<style>
:root {
  --heron-olive:#142B49;
  --heron-olive-2:#244D78;
  --heron-paper:#F4F6FA;
  --heron-line:#E2E8F0;
  --heron-muted:#64748B;
  --heron-navy:#142B49;
  --heron-blue:#315F91;
  --heron-surface:#FFFFFF;
}
html, body, [data-testid="stAppViewContainer"] {
  background:#F4F6FA !important;
  color:#192B42;
  font-family:Inter, "Segoe UI", Arial, sans-serif;
}
.block-container {
  max-width:1500px;
  padding:1.4rem 2.2rem 3rem;
}
[data-testid="stSidebar"] {
  background:#FFFFFF !important;
  border-right:1px solid #E2E8F0 !important;
  box-shadow:2px 0 12px rgba(20,43,73,.025);
}
[data-testid="stSidebar"] .heron-brand { color:#142B49 !important; }
[data-testid="stSidebar"] .heron-mark {
  background:#142B49 !important;
  color:#FFFFFF !important;
  box-shadow:0 2px 6px rgba(20,43,73,.16);
}
[data-testid="stSidebar"] .stButton button {
  border-radius:9px;
  color:#34465E;
}
[data-testid="stSidebar"] .stButton button:hover {
  background:#EDF3FA !important;
  color:#173D67 !important;
}
.heron-topbar {
  border-bottom:1px solid #E2E8F0;
}
.heron-brand, .heron-nav-label { color:#142B49 !important; }
.heron-system { color:#64748B !important; }
.heron-eyebrow, .heron-workspace-kicker {
  color:#315F91 !important;
}
.heron-hero h1 {
  color:#142B49 !important;
  font-size:clamp(1.65rem,2.5vw,2.25rem) !important;
  letter-spacing:-.025em;
}
.heron-hero p, .heron-workspace-help {
  color:#64748B !important;
}
.heron-card, .heron-workspace-panel {
  background:#FFFFFF !important;
  border:1px solid #E2E8F0 !important;
  border-radius:13px !important;
  box-shadow:0 2px 8px rgba(20,43,73,.035);
}
.heron-card-title, .heron-workspace-title {
  color:#192F4A !important;
}
.heron-card-icon {
  background:#EAF0F7 !important;
  color:#244D78 !important;
}
.heron-card-desc { color:#64748B !important; }
.heron-task-chip {
  background:#EAF0F7 !important;
  color:#244D78 !important;
}
.heron-file-placeholder {
  background:#F7F9FC !important;
  border-color:#CBD5E1 !important;
}
[data-testid="stMetric"] {
  background:#FFFFFF !important;
  border:1px solid #E2E8F0 !important;
  border-radius:12px !important;
  padding:1rem 1.1rem !important;
  box-shadow:0 2px 8px rgba(20,43,73,.035);
}
[data-testid="stMetricLabel"] {
  color:#64748B !important;
  font-weight:600;
}
[data-testid="stMetricValue"] {
  color:#142B49 !important;
  font-weight:700;
}
[data-testid="stDataFrame"], [data-testid="stTable"] {
  border:1px solid #E2E8F0 !important;
  border-radius:11px !important;
  overflow:hidden;
}
[data-testid="stExpander"] {
  background:#FFFFFF !important;
  border:1px solid #E2E8F0 !important;
  border-radius:11px !important;
}
[data-testid="stFileUploader"] {
  background:#FFFFFF !important;
  border:1px solid #E2E8F0 !important;
  border-radius:13px !important;
  box-shadow:0 2px 8px rgba(20,43,73,.03);
}
[data-testid="stFileUploader"] section {
  background:#F7F9FC !important;
  border:1px dashed #B8C7D9 !important;
  border-radius:10px !important;
}
[data-testid="stTextInput"] input,
[data-testid="stTextArea"] textarea,
[data-testid="stNumberInput"] input {
  border-radius:8px !important;
  border-color:#CBD5E1 !important;
  background:#FFFFFF !important;
}
[data-baseweb="select"] > div {
  border-color:#CBD5E1 !important;
  border-radius:8px !important;
}
.stButton button[kind="primary"],
[data-testid="stFormSubmitButton"] button {
  background:#173D67 !important;
  border:1px solid #173D67 !important;
  color:#FFFFFF !important;
  border-radius:8px !important;
  font-weight:600 !important;
  min-height:2.55rem;
}
.stButton button[kind="primary"]:hover,
[data-testid="stFormSubmitButton"] button:hover {
  background:#244F7D !important;
  border-color:#244F7D !important;
}
.stButton button, [data-testid="stDownloadButton"] button {
  border-radius:8px;
}
.stButton button:focus-visible,
input:focus-visible, textarea:focus-visible {
  outline:2px solid #4A80B8 !important;
  outline-offset:2px;
}
[data-baseweb="tab"] {
  color:#52657D;
  font-weight:600;
}
[data-baseweb="tab"][aria-selected="true"] {
  color:#173D67 !important;
}
.heron-section-title {
  color:#64748B !important;
}
@media (max-width:900px) {
  .block-container { padding:1rem 1rem 2rem; }
}
@media (max-width:700px) {
  .block-container { padding:.8rem .75rem 1.5rem; }
}
</style>
"""
# Navigation
# ---------------------------------------------------------------------------
# Each menu: (section_key, popover_label, column_width, items)
# Each item: (item_key, title, description, scroll_target or None)
NAV_MENUS = [
    (
        "document_processing",
        "Document Processing ▾",
        1.45,
        [
            (
                "processing_jobs",
                "Processing jobs",
                "Create and track processing jobs",
                "document-processing",
            ),
            (
                "document_identification",
                "Document Identification",
                "Identify the type of each document",
                "process",
            ),
            ("classification", "Classification", "Classify every page", "scan-report"),
        ],
    ),
    (
        "ingest",
        "Ingest ▾",
        0.75,
        [
            ("upload", "Upload", "Index a single PDF", None),
            ("zip_upload", "ZIP Upload", "Index a ZIP of PDFs", "document-processing"),
            (
                "bulk_upload",
                "Bulk Upload",
                "Select multiple PDFs and/or ZIP files",
                None,
            ),
            (
                "sftp_upload",
                "SFTP Upload",
                "Connect to an SFTP folder and scan PDFs/ZIPs",
                None,
            ),
        ],
    ),
    (
        "process",
        "Process ▾",
        0.70,
        [
            ("document_id", "Document ID", "Identify document types", "process"),
            ("classification", "Classification", "Classify every page", "scan-report"),
            (
                "document_extract",
                "Document Extract",
                "Extract fields with a schema",
                None,
            ),
            ("signature", "Signature", "Find signatures on pages", None),
            (
                "rag_report_generation",
                "RAG Report Generation",
                "Run a checklist on a collection",
                None,
            ),
            (
                "audit_evidence",
                "Audit Evidence",
                "Search evidence for an audit job",
                "reports",
            ),
            (
                "audit_process",
                "Audit Process",
                "Review audit evidence with the model",
                "audit-action",
            ),
            ("workflow", "Work Flow", "SFTP pull to audit, end to end", None),
            ("database", "Database", "PostgreSQL database dashboard", None),
        ],
    ),
    (
        "reports_search",
        "Reports & Search ▾",
        1.25,
        [
            ("report", "Report", "View generated reports", "reports"),
            (
                "workflow_reports",
                "Work Flow reports",
                "All audit pipeline reports",
                "reports",
            ),
            ("search", "Search", "Hybrid document search", None),
            ("chat", "Chat", "Ask questions about documents", None),
            ("prompt", "Prompt", "Run prompts on documents", None),
        ],
    ),
    (
        "monitor",
        "Monitoring ▾",
        0.75,
        [
            ("monitor_overview", "Overview", "Application and audit health", None),
            ("ollama_qdrant", "Ollama", "Service availability", None),
        ],
    ),
]


# Only menu entries with a working screen are shown.
_WORKING_MENU_KEYS = {
    "processing_jobs",
    "document_identification",
    "classification",
    "document_id",
    "upload",
    "zip_upload",
    "bulk_upload",
    "sftp_upload",
    "chat",
    "report",
    "workflow_reports",
    "audit_evidence",
    "audit_process",
    "overview",
    "monitor_overview",
    "ollama_qdrant",
    "database",
}
NAV_MENUS = [
    (
        key,
        label,
        width,
        [
            i
            for i in items
            if i[0] in _WORKING_MENU_KEYS
            and not (key == "monitor" and i[0] == "workflow")
        ],
    )
    for key, label, width, items in NAV_MENUS
]
NAV_MENUS = [menu for menu in NAV_MENUS if menu[3]]


def _heron_jump(target):
    st.session_state["_heron_scroll_target"] = target


def _select_document_type(label, target="upload-documents"):
    """Select a document category and take the user to the upload area."""
    st.session_state["_heron_selected_document_type"] = label
    st.session_state["_heron_scroll_target"] = target


def _clear_document_type():
    st.session_state.pop("_heron_selected_document_type", None)


def _document_type_pattern(label):
    return {
        "Loan agreement": r"Legal / Agreement|Security / Hypothecation",
        "Bank statement": r"Bank Statement",
        "KYC / Identity": r"KYC / Identity",
        "Sanction letter": r"Sanction Letter",
        "Property papers": r"Property / Collateral",
    }.get(label)


def _open_overview_inline():
    """Show Overview as an inline panel below the navigation, not a modal."""
    st.session_state["_heron_active_menu"] = None
    st.session_state.pop("_heron_menu_dialog", None)
    st.session_state["_heron_show_overview"] = True


def _close_overview_inline():
    st.session_state["_heron_show_overview"] = False


def render_inline_overview():
    """Render the Overview panel in normal page flow directly below navigation."""
    if not st.session_state.get("_heron_show_overview"):
        return

    with st.container(key="heron_inline_overview"):
        title_col, close_col = st.columns([8, 1], vertical_alignment="center")
        with title_col:
            st.subheader("Overview")
        with close_col:
            st.button("×", key="close_inline_overview", on_click=_close_overview_inline)

        st.caption("Health, totals and collections")
        status_class, status_label = check_hardware()
        st.markdown("**Current local hardware check**")
        st.write(status_label)

        scan_report = st.session_state.get("scan_report")
        findings = st.session_state.get("audit_findings")
        loans = st.session_state.get("audit_loans")

        metric_cols = st.columns(3)
        with metric_cols[0]:
            st.metric(
                "Documents scanned", len(scan_report) if scan_report is not None else 0
            )
        with metric_cols[1]:
            st.metric("Loans audited", len(loans) if loans is not None else 0)
        with metric_cols[2]:
            st.metric("Audit findings", len(findings) if findings is not None else 0)

        if scan_report is None and findings is None and loans is None:
            st.info(
                "Upload and scan a ZIP, then run the loan audit to populate portfolio totals."
            )


def _safe_archive_name(name):
    """Return a safe relative archive name, or None for unsafe paths."""
    name = str(name).replace("\\", "/")
    parts = Path(name).parts
    if not name or name.startswith("/") or Path(name).is_absolute() or ".." in parts:
        return None
    return "/".join(part for part in parts if part not in ("", "."))


def _make_batch_zip(files):
    """Combine selected PDFs and ZIP contents into one scanner-compatible ZIP."""
    buffer = BytesIO()
    written = 0
    total_size = 0
    _check_upload_size(sum(len(f.getvalue()) for f in files), len(files))
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as out_zip:
        for index, uploaded in enumerate(files, start=1):
            name = Path(uploaded.name).name
            payload = uploaded.getvalue()
            if name.lower().endswith(".pdf"):
                total_size += len(payload)
                _check_upload_size(total_size, written + 1)
                out_zip.writestr(f"batch_{index:03d}/{name}", payload)
                written += 1
            elif name.lower().endswith(".zip"):
                try:
                    with zipfile.ZipFile(BytesIO(payload)) as source_zip:
                        for entry in source_zip.infolist():
                            if entry.is_dir():
                                continue
                            total_size += entry.file_size
                            _check_upload_size(total_size, written + 1)
                            safe_name = _safe_archive_name(entry.filename)
                            if not safe_name:
                                # Preserve the unsafe path so the scanner can report/reject it.
                                safe_name = entry.filename
                            out_zip.writestr(
                                f"batch_{index:03d}/{name}/{safe_name}",
                                source_zip.read(entry),
                            )
                            written += 1
                except zipfile.BadZipFile:
                    raise ValueError(f"'{name}' is not a valid ZIP file.")
            else:
                raise ValueError(
                    f"Unsupported file type: {name}. Upload PDF or ZIP files."
                )
    if written == 0:
        raise ValueError("No files were found in the selected upload(s).")
    return buffer.getvalue(), written


def _sftp_download_batch(host, port, username, password, remote_path, max_files=100):
    """Download PDF/ZIP files from an SFTP folder; requires optional paramiko."""
    try:
        import paramiko
    except ImportError as exc:
        raise RuntimeError(
            "SFTP support requires Paramiko. Install it with: pip install paramiko"
        ) from exc
    if not host.strip() or not username.strip() or not remote_path.strip():
        raise ValueError("Enter the SFTP host, username, and remote folder.")
    client = paramiko.SSHClient()
    client.load_system_host_keys()
    # Refuse unknown host keys rather than silently trusting an unverified server.
    client.set_missing_host_key_policy(paramiko.RejectPolicy())
    try:
        client.connect(
            hostname=host.strip(),
            port=int(port),
            username=username.strip(),
            password=password,
            timeout=20,
            banner_timeout=20,
            auth_timeout=20,
            allow_agent=False,
            look_for_keys=False,
        )
        sftp = client.open_sftp()
        try:
            names = sorted(
                sftp.listdir_attr(remote_path.strip()),
                key=lambda item: item.filename.lower(),
            )
            selected = [
                item
                for item in names
                if not item.filename.startswith(".")
                and item.filename.lower().endswith((".pdf", ".zip"))
            ]
            if not selected:
                raise ValueError(
                    "No PDF or ZIP files were found directly in that SFTP folder."
                )
            if len(selected) > max_files:
                raise ValueError(
                    f"The SFTP folder contains more than {max_files} eligible files."
                )
            _check_upload_size(
                sum(item.st_size or 0 for item in selected), len(selected)
            )
            downloaded = []
            for index, item in enumerate(selected, start=1):
                remote_file = remote_path.rstrip("/") + "/" + item.filename
                with sftp.open(remote_file, "rb") as remote_handle:
                    data = remote_handle.read()
                downloaded.append((item.filename, data))
            buffer = BytesIO()
            count = 0
            unpacked = 0
            with zipfile.ZipFile(
                buffer, "w", compression=zipfile.ZIP_DEFLATED
            ) as out_zip:
                for index, (name, data) in enumerate(downloaded, start=1):
                    if name.lower().endswith(".pdf"):
                        unpacked += len(data)
                        _check_upload_size(unpacked, count + 1)
                        out_zip.writestr(f"sftp_{index:03d}/{Path(name).name}", data)
                        count += 1
                    else:
                        try:
                            with zipfile.ZipFile(BytesIO(data)) as source_zip:
                                for entry in source_zip.infolist():
                                    if entry.is_dir():
                                        continue
                                    unpacked += entry.file_size
                                    _check_upload_size(unpacked, count + 1)
                                    safe_name = (
                                        _safe_archive_name(entry.filename)
                                        or entry.filename
                                    )
                                    out_zip.writestr(
                                        f"sftp_{index:03d}/{Path(name).stem}/{safe_name}",
                                        source_zip.read(entry),
                                    )
                                    count += 1
                        except zipfile.BadZipFile:
                            raise ValueError(f"Remote ZIP '{name}' is invalid.")
            if count == 0:
                raise ValueError("The remote folder contained no files to scan.")
            return buffer.getvalue(), len(downloaded), count
        finally:
            sftp.close()
    finally:
        client.close()


def _open_menu_dialog(section_key, item_key, title, description):
    """Open a menu item; Overview is always inline, never a dialog."""
    st.session_state["_heron_active_menu"] = None
    if item_key == "overview":
        st.session_state.pop("_heron_menu_dialog", None)
        st.session_state["_heron_show_overview"] = True
        return
    st.session_state["_heron_show_overview"] = False
    st.session_state["_heron_menu_dialog"] = {
        "section": section_key,
        "key": item_key,
        "title": title,
        "description": description,
    }


def _close_menu_dialog():
    st.session_state.pop("_heron_menu_dialog", None)


def _database_table_counts(engine):
    """(table name, row count) for every table in the public schema. Read-only."""
    from sqlalchemy import func, inspect, select, table

    names = sorted(inspect(engine).get_table_names(schema="public"))
    with engine.connect() as connection:
        return [
            (
                name,
                connection.execute(
                    select(func.count()).select_from(table(name, schema="public"))
                ).scalar_one(),
            )
            for name in names
        ]


def _render_database_tables():
    """List the database tables with row counts; no row contents are shown."""
    try:
        rows = _database_table_counts(_structured_findings_engine())
    except Exception as exc:
        # The exception text can carry connection details, so show only its type.
        st.error(f"Could not read the database ({type(exc).__name__}).")
        return
    st.metric("Tables", len(rows))
    st.dataframe(
        [{"Table": name, "Rows": count} for name, count in rows],
        use_container_width=True,
        hide_index=True,
        height=36 * (len(rows) + 1),
    )


@st.dialog("HeronIDP workspace", width="large")
def render_navigation_dialog(item):
    """Render a selected navigation module with verified, read-only monitoring and setup checks."""
    item_key = item["key"]
    st.subheader(item["title"])
    st.write(item["description"])

    if item_key == "chat":
        # Prefix keeps widget keys unique: main() renders the same Q&A panel.
        render_document_qa(prefix="dlg_")

    if item_key in {"upload", "zip_upload", "bulk_upload", "sftp_upload"}:
        if item_key == "upload":
            selected = st.file_uploader(
                "Select one PDF", type=["pdf"], key="menu_single_pdf"
            )
            if selected is not None and st.button(
                "Scan single PDF", type="primary", key="menu_single_scan"
            ):
                with st.spinner("Scanning PDF..."):
                    try:
                        scan_upload(selected.name, selected.getvalue())
                        st.success("Scan completed.")
                    except Exception as exc:
                        st.error(f"Could not scan PDF: {exc}")
        elif item_key == "zip_upload":
            selected = st.file_uploader(
                "Select one ZIP containing loan documents",
                type=["zip"],
                key="menu_zip_file",
            )
            if selected is not None and st.button(
                "Scan ZIP", type="primary", key="menu_zip_scan"
            ):
                with st.spinner("Scanning ZIP contents..."):
                    try:
                        scan_upload(selected.name, selected.getvalue())
                        st.success("ZIP scan completed.")
                    except Exception as exc:
                        st.error(f"Could not scan ZIP: {exc}")
        elif item_key == "bulk_upload":
            selected = st.file_uploader(
                "Select multiple PDFs and/or ZIP files",
                type=["pdf", "zip"],
                accept_multiple_files=True,
                key="menu_bulk_files",
            )
            if selected and st.button(
                "Scan bulk selection", type="primary", key="menu_bulk_scan"
            ):
                with st.spinner(f"Preparing {len(selected)} selected file(s)..."):
                    try:
                        batch_data, item_count = _make_batch_zip(selected)
                        scan_upload("bulk_upload_batch.zip", batch_data)
                        st.success(
                            f"Bulk scan completed: {len(selected)} upload(s), {item_count} archive item(s)."
                        )
                    except Exception as exc:
                        st.error(f"Could not scan bulk selection: {exc}")
        else:
            st.caption(
                "Connect to an SFTP folder and scan the PDF/ZIP files found directly in it. Credentials are used for this connection only."
            )
            host = st.text_input(
                "SFTP host", key="menu_sftp_host", placeholder="sftp.example.com"
            )
            port = st.number_input(
                "Port",
                min_value=1,
                max_value=65535,
                value=22,
                step=1,
                key="menu_sftp_port",
            )
            username = st.text_input("Username", key="menu_sftp_username")
            password = st.text_input(
                "Password", type="password", key="menu_sftp_password"
            )
            remote_path = st.text_input(
                "Remote folder", value="/incoming", key="menu_sftp_path"
            )
            if st.button(
                "Connect & scan SFTP folder", type="primary", key="menu_sftp_scan"
            ):
                with st.spinner("Connecting and downloading eligible files..."):
                    try:
                        batch_data, downloaded_count, item_count = _sftp_download_batch(
                            host, int(port), username, password, remote_path
                        )
                        scan_upload("sftp_download_batch.zip", batch_data)
                        st.success(
                            f"SFTP scan completed: downloaded {downloaded_count} file(s), scanned {item_count} archive item(s)."
                        )
                    except Exception as exc:
                        st.error(f"SFTP upload failed: {exc}")

    scan_related = {
        "processing_jobs",
        "document_identification",
        "classification",
        "document_id",
        "ingestion",
        "processes",
    }
    if item_key in scan_related:
        scan_report = st.session_state.get("scan_report")
        if scan_report is not None:
            st.markdown("#### Latest document scan")
            st.dataframe(scan_report, use_container_width=True)
        else:
            st.info(
                "No scan results are available yet. Use ZIP Upload to scan a document batch."
            )

    audit_related = {
        "report",
        "workflow_reports",
        "audit_evidence",
        "audit_process",
    }
    if item_key in audit_related:
        findings = st.session_state.get("audit_findings")
        if findings is not None:
            st.markdown("#### Available audit findings")
            st.dataframe(findings, use_container_width=True)
        else:
            st.info("No audit findings are available in this session yet.")

    if item_key == "database":
        _render_database_tables()

    if item_key == "monitor_overview":
        st.markdown("#### Operational overview")
        health_col, database_col, cpu_col, memory_col = st.columns(4)
        with health_col:
            status_class, status_label = check_hardware()
            st.metric(
                "Application host",
                "Operational" if status_class == "system-ok" else "Attention",
            )
            st.caption(status_label)

        try:
            import psutil

            cpu_percent = psutil.cpu_percent(interval=0.15)
            memory_percent = psutil.virtual_memory().percent
        except (ImportError, OSError, RuntimeError):
            cpu_percent = memory_percent = None
        with cpu_col:
            st.metric(
                "CPU usage",
                f"{cpu_percent:.0f}%" if cpu_percent is not None else "Unavailable",
            )
        with memory_col:
            st.metric(
                "Memory usage",
                f"{memory_percent:.0f}%"
                if memory_percent is not None
                else "Unavailable",
            )

        database_ok = False
        case_count = pending_count = completed_count = exception_count = (
            document_count
        ) = None

        try:
            import psycopg

            with (
                psycopg.connect(
                    _workflow_db_url(),
                    connect_timeout=5,
                    options="-c default_transaction_read_only=on",
                ) as db,
                db.cursor() as cur,
            ):
                cur.execute("SELECT 1")
                database_ok = True

                cur.execute("""
                        SELECT table_name
                        FROM information_schema.tables
                        WHERE table_schema = 'public'
                    """)
                tables = {row[0] for row in cur.fetchall()}

                if "audit_cases" in tables:
                    cur.execute("SELECT COUNT(*) FROM audit_cases")
                    case_count = cur.fetchone()[0]

                    cur.execute("""
                            SELECT status FROM audit_cases
                        """)
                    statuses = [
                        str(row[0] or "").strip().casefold() for row in cur.fetchall()
                    ]
                    done_values = {
                        "complete",
                        "completed",
                        "closed",
                        "approved",
                        "done",
                    }
                    completed_count = sum(value in done_values for value in statuses)
                    pending_count = case_count - completed_count

                if "audit_exceptions" in tables:
                    cur.execute("""
                            SELECT COUNT(*)
                            FROM audit_exceptions
                            WHERE LOWER(COALESCE(status, '')) NOT IN (
                                'complete', 'completed', 'closed',
                                'approved', 'done', 'resolved'
                            )
                        """)
                    exception_count = cur.fetchone()[0]

                if "case_document_versions" in tables:
                    cur.execute("SELECT COUNT(*) FROM case_document_versions")
                    document_count = cur.fetchone()[0]

                elif "audit_cases" in tables:
                    cur.execute("""
                            SELECT column_name
                            FROM information_schema.columns
                            WHERE table_schema = 'public'
                              AND table_name = 'audit_cases'
                        """)
                    columns = {row[0] for row in cur.fetchall()}

                    if "documents_json" in columns:
                        cur.execute("SELECT documents_json FROM audit_cases")
                        document_count = 0
                        for (raw,) in cur.fetchall():
                            try:
                                document_count += len(json.loads(raw or "[]"))
                            except (TypeError, ValueError):
                                continue

        except Exception:
            logger.exception("Monitoring overview PostgreSQL check failed")
            database_ok = False

        with database_col:
            st.metric(
                "Workflow database", "Connected" if database_ok else "Unavailable"
            )
            st.caption("Read-only connectivity check")

        st.markdown("#### Audit statistics")
        metrics = [
            ("Total cases", case_count),
            ("Pending reviews", pending_count),
            ("Completed audits", completed_count),
            ("Open exceptions", exception_count),
            ("Documents processed", document_count),
        ]
        cols = st.columns(len(metrics))
        for col, (label, value) in zip(cols, metrics):
            with col:
                st.metric(label, f"{value:,}" if value is not None else "—")
        if not database_ok:
            st.info(
                "Audit statistics are unavailable because the workflow database could not be read."
            )
        elif case_count is None:
            st.info("No audit case data is available yet.")
        st.caption(
            "Metrics are read from the local workflow database. A dash means the source field is not available."
        )
        return

    if item_key == "ollama_qdrant":
        from datetime import datetime

        from src.monitoring.inventory import (
            ROOT as MONITOR_ROOT,
            build_inventory,
            env as env_setting,
            command_output,
            summarise,
            to_csv,
            to_json,
        )

        st.markdown("#### System component inventory")
        st.caption(
            "Every row is a live check that runs on each view. Unresponsive means the "
            "check ran and got no answer. Not configured means the setting this check "
            "needs is missing. Not verified means the check could not complete."
        )

        try:
            table_count = len(_database_table_counts(_structured_findings_engine()))
            db_status, db_detail = "Connected", f"{table_count} tables"
        except Exception as exc:
            db_status, db_detail = "Unresponsive", f"Database check failed: {type(exc).__name__}"

        redis_url = os.environ.get("PKCE_REDIS_URL")
        if not redis_url:
            try:
                redis_url = st.secrets["redis"]["url"]
            except Exception:
                redis_url = None

        docker_version = (command_output(["docker", "info", "--format", "{{.ServerVersion}}"]) or "").strip() or None
        tess_ok, tess_detail, tess_version = get_tesseract_status()
        checked_at = datetime.now().astimezone()

        cfg = {
            "ollama_url": env_setting("OLLAMA_BASE_URL", "http://10.22.39.192:11434").strip().rstrip("/"),
            "ollama_model": env_setting("OLLAMA_MODEL", "qwen3-vl:8b-instruct").strip(),
            "embed_model": (env_setting("OLLAMA_EMBED_MODEL") or "").strip() or None,
            "api_base": env_setting("HERONIDP_API_BASE", "http://127.0.0.1:8001").strip().rstrip("/"),
            "keycloak_url": env_setting("KEYCLOAK_URL", "http://127.0.0.1:8081").strip().rstrip("/"),
            "redis_url": redis_url,
            "db_status": db_status,
            "db_detail": db_detail,
            "tesseract": (tess_ok, tess_version or tess_detail),
            # PowerShell is excluded so the query does not match its own command line.
            "host_processes": command_output([
                "powershell", "-NoProfile", "-NonInteractive", "-Command",
                "Get-CimInstance Win32_Process | "
                "Where-Object { $_.Name -ne 'powershell.exe' -and "
                "$_.CommandLine -match 'celery' } | "
                "Select-Object -ExpandProperty CommandLine",
            ]),
            "container_names": command_output(["docker", "ps", "--format", "{{.Names}}"]),
            "docker_version": docker_version,
            "wsl_state": (command_output([
                "powershell", "-NoProfile", "-NonInteractive", "-Command",
                "(Get-Service -Name WslService).Status",
            ]) or "").strip(),
            "https_domain": (env_setting("HERON_DOMAIN") or "").strip() or None,
            "storage_path": (env_setting("DOCUMENT_STORAGE_PATH") or "").strip() or None,
            "project_root": str(MONITOR_ROOT),
        }

        rows = build_inventory(cfg)
        counts = summarise(rows)

        summary_cols = st.columns(4)
        summary_cols[0].metric("Running / healthy", counts["ok"])
        summary_cols[1].metric("Problems", counts["problem"])
        summary_cols[2].metric("Not configured / not verified", counts["other"])
        summary_cols[3].metric("Total checks", counts["total"])

        st.dataframe(rows, use_container_width=True, hide_index=True)

        stamp = checked_at.strftime("%Y%m%d_%H%M%S")
        download_csv, download_json = st.columns(2)
        with download_csv:
            st.download_button(
                "Download status (CSV)",
                data=to_csv(rows, checked_at),
                file_name=f"heronidp_status_{stamp}.csv",
                mime="text/csv",
                on_click="ignore",
                key="monitor_status_csv",
            )
        with download_json:
            st.download_button(
                "Download status (JSON)",
                data=to_json(rows, checked_at),
                file_name=f"heronidp_status_{stamp}.json",
                mime="application/json",
                on_click="ignore",
                key="monitor_status_json",
            )

        st.caption(
            "Not configured or not verified does not mean stopped. Not detected means "
            "nothing answered on the tool's usual local port."
        )
        st.caption("Last checked: " + checked_at.strftime("%d %b %Y, %H:%M:%S %Z"))
        return

    implemented_keys = (
        scan_related
        | audit_related
        | {
            "zip_upload",
            "upload",
            "bulk_upload",
            "sftp_upload",
            "chat",
            "monitor_overview",
            "ollama_qdrant",
                    "database",
        }
    )
    if item_key not in implemented_keys:
        st.warning(
            "This menu item is a navigation placeholder in the supplied app.py. "
            "Its separate page or backend workflow is not implemented in this file."
        )

    if st.button("Close", key=f"close_menu_dialog_{item_key}"):
        _close_menu_dialog()
        st.rerun()


def render_pending_navigation_dialog():
    item = st.session_state.get("_heron_menu_dialog")
    if item and item.get("key") == "overview":
        # Safety guard for a stale session/modal state from earlier app versions.
        st.session_state.pop("_heron_menu_dialog", None)
        st.session_state["_heron_show_overview"] = True
        render_inline_overview()
        return
    if item:
        render_navigation_dialog(item)


def _toggle_navigation_menu(section_key):
    """Expand/collapse one full-width navigation dropdown."""
    current = st.session_state.get("_heron_active_menu")
    st.session_state["_heron_active_menu"] = (
        None if current == section_key else section_key
    )


def render_menu_item(section_key, item_key, title, description, target=None):
    """Render a compact dropdown row that opens its module in a dialog."""
    title_col, description_col = st.columns([2.2, 5.8], vertical_alignment="center")
    with title_col:
        if item_key == "overview":
            st.button(
                title,
                key=f"heron_dropdown_entry_{section_key}_{item_key}",
                use_container_width=True,
                on_click=_open_overview_inline,
            )
        else:
            st.button(
                title,
                key=f"heron_dropdown_entry_{section_key}_{item_key}",
                use_container_width=True,
                on_click=_open_menu_dialog,
                args=(section_key, item_key, title, description),
            )
    with description_col:
        st.caption(description)


def _set_active_task(task):
    st.session_state["_heron_active_task"] = task
    st.session_state.pop("_heron_menu_dialog", None)
    st.session_state["_heron_show_overview"] = False
    destinations = {
        "Scan documents": "Documents",
        "Extract details": "Documents",
        "Check signatures": "Documents",
        "Audit findings": "Findings & Exceptions",
        "Reports & downloads": "Reports",
    }
    st.session_state["heron_workspace_tabs"] = destinations.get(task, "Documents")


def _rule_id(prefix, field, evidence):
    """ID tied to the field and evidence, so decisions never move to another finding."""
    slug = re.sub(r"[^A-Z0-9]+", "-", field.upper()).strip("-")
    return f"{prefix}-{slug}-{hashlib.sha256(evidence.encode('utf-8')).hexdigest()[:8]}"


_FIELD_DOCUMENT_TYPES = {
    "Borrower name": {"Sanction Letter", "Legal / Agreement"},
    "Co-borrower name": {"Sanction Letter", "Legal / Agreement"},
    "Loan amount": {"Sanction Letter", "Legal / Agreement"},
    "Interest rate / ROI": {"Sanction Letter", "Legal / Agreement"},
    "Loan tenure": {"Sanction Letter", "Legal / Agreement", "Repayment / Servicing"},
    "EMI": {"Sanction Letter", "Legal / Agreement", "Repayment / Servicing"},
}
_FINDING_COLUMNS = [
    "Rule",
    "Severity",
    "Result",
    "Field",
    "Scope",
    "Documents",
    "Details",
    "Source evidence",
    "Recommended action",
]


def _page_text(value):
    if value is None or (not isinstance(value, str) and pd.isna(value)):
        return ""
    text = str(value).strip()
    return "" if text.lower() in {"nan", "none", "<na>"} else text


def compute_cross_document_findings(extraction, scan_report):
    """Pure function: return the findings DataFrame. No Streamlit state is touched.

    Compares the six canonical loan fields across documents. Missing extraction is
    reported as missing, never as a mismatch."""
    if (
        extraction is None
        or not isinstance(extraction, pd.DataFrame)
        or extraction.empty
        or not {"Document", "Field", "Value"}.issubset(extraction.columns)
    ):
        return pd.DataFrame(
            [
                {
                    "Rule": "DATA-001",
                    "Severity": "Info",
                    "Result": "Not run",
                    "Field": "",
                    "Scope": "Cross-document",
                    "Documents": "",
                    "Details": "No extracted field rows are available. Scan documents first.",
                    "Source evidence": "",
                    "Recommended action": "Scan the documents, then run the checks.",
                }
            ],
            columns=_FINDING_COLUMNS,
        )

    work = extraction.copy()
    work["_canonical"] = work["Field"].map(canonical_field_of)
    work = work[work["_canonical"].notna()]

    doc_type_by_name = {}
    if isinstance(scan_report, pd.DataFrame) and {"Document", "Document type"}.issubset(
        scan_report.columns
    ):
        doc_type_by_name = dict(
            zip(
                scan_report["Document"].astype(str),
                scan_report["Document type"].astype(str),
            )
        )

    findings = []

    def where(reading):
        page = reading["page"]
        return reading["doc"] + (f" (page {page})" if page else "")

    def evidence_of(reading):
        raw = re.sub(r"\s+", " ", str(reading["raw"]))[:120]
        return (
            f"{reading['doc']} | page {reading['page'] or 'n/a'} | "
            f"{reading['label']}: {raw} | confidence {reading['confidence']}"
        )

    def add(
        prefix,
        field,
        result,
        severity,
        scope,
        documents,
        details,
        evidence,
        action,
        key,
    ):
        findings.append(
            {
                "Rule": _rule_id(prefix, field, f"{result}|{key}"),
                "Severity": severity,
                "Result": result,
                "Field": field,
                "Scope": scope,
                "Documents": "; ".join(documents),
                "Details": details,
                "Source evidence": " || ".join(evidence),
                "Recommended action": action,
            }
        )

    for canonical in _CORE_FIELDS:
        tolerance = _CORE_TOLERANCE.get(canonical, 0.0)
        expected_types = _FIELD_DOCUMENT_TYPES.get(canonical, set())
        eligible = [d for d, t in doc_type_by_name.items() if t in expected_types]
        subset = work[
            (work["_canonical"] == canonical)
            & (work["Document"].astype(str).isin(eligible))
        ]

        readings, unusable = [], {}
        for _, row in subset.iterrows():
            doc = str(row.get("Document", ""))
            canon = _core_canonical(canonical, row.get("Value"))
            if canon is None:
                unusable.setdefault(doc, []).append(str(row.get("Value", "")))
                continue
            conf = row.get("Confidence", "")
            readings.append(
                {
                    "doc": doc,
                    "page": _page_text(row.get("Page")),
                    "canon": canon,
                    "raw": row.get("Value", ""),
                    "label": str(row.get("Field", "")),
                    "confidence": ""
                    if conf is None or (not isinstance(conf, str) and pd.isna(conf))
                    else conf,
                }
            )

        docs_with = []
        for reading in readings:
            if reading["doc"] not in docs_with:
                docs_with.append(reading["doc"])
        missing_docs = [d for d in eligible if d not in docs_with]

        clusters = []
        for reading in readings:
            for cluster in clusters:
                a, b = reading["canon"], cluster[0]["canon"]
                same = (
                    abs(a - b) <= tolerance + 1e-9
                    if isinstance(a, float) and isinstance(b, float)
                    else a == b
                )
                if same:
                    cluster.append(reading)
                    break
            else:
                clusters.append([reading])
        all_evidence = [evidence_of(r) for r in readings]

        if not readings:
            if len(eligible) != 1:
                add(
                    "X-DOC",
                    canonical,
                    "Field not extracted",
                    "Review",
                    "Cross-document",
                    eligible,
                    "No usable value was extracted for this field from any scanned "
                    "document. This is a missing extraction, not a mismatch.",
                    [
                        f"{d}: extractor returned {'; '.join(v)}"
                        for d, v in unusable.items()
                    ],
                    "Locate the field in the original documents and verify OCR/wording.",
                    "none",
                )
        elif len(docs_with) < 2:
            only = readings[0]
            if len(eligible) >= 2:
                add(
                    "X-DOC",
                    canonical,
                    "Insufficient evidence",
                    "Review",
                    "Cross-document",
                    eligible,
                    f"A usable value ({_format_core(canonical, only['canon'])}) was found "
                    f"only in {where(only)}; no usable value from: "
                    f"{', '.join(missing_docs)}. Comparison needs at least two documents.",
                    all_evidence,
                    "Check the source pages of the other documents for this field.",
                    repr(only["canon"]),
                )
            else:
                add(
                    "X-DOC",
                    canonical,
                    "Insufficient evidence",
                    "Info",
                    "Cross-document",
                    docs_with,
                    f"Only one document ({where(only)}) provides {canonical}: "
                    f"{_format_core(canonical, only['canon'])}. "
                    "Cross-document comparison is not possible.",
                    all_evidence,
                    "Upload the related loan documents to enable comparison.",
                    repr(only["canon"]),
                )
        elif len(clusters) > 1:
            parts = [
                f"{_format_core(canonical, c[0]['canon'])} in "
                + ", ".join(where(r) for r in c)
                for c in clusters
            ]
            add(
                "X-DOC",
                canonical,
                "Potential mismatch",
                "Major",
                "Cross-document",
                docs_with,
                "Different normalized values appear across documents: "
                + " | ".join(parts),
                all_evidence,
                "Compare the cited source pages and confirm which value is correct.",
                " | ".join(parts),
            )
        else:
            cluster = clusters[0]
            spread = (
                max(r["canon"] for r in cluster) - min(r["canon"] for r in cluster)
                if isinstance(cluster[0]["canon"], float)
                else 0
            )
            note = (
                f" Values differ by INR {spread:,.2f}, within the INR {tolerance:g} "
                "rounding tolerance."
                if spread > 1e-9
                else ""
            )
            add(
                "X-DOC",
                canonical,
                "Consistent in available evidence",
                "Info",
                "Cross-document",
                docs_with,
                f"{_format_core(canonical, cluster[0]['canon'])} in {len(docs_with)} "
                "documents: "
                + ", ".join(where(r) for r in cluster)
                + "."
                + note
                + " Confirm source evidence manually.",
                all_evidence,
                "No action unless source verification is required.",
                repr(cluster[0]["canon"]),
            )

        if readings and len(docs_with) >= 2 and missing_docs:
            add(
                "X-DOC-MISSING",
                canonical,
                "Incomplete evidence",
                "Review",
                "Cross-document",
                missing_docs,
                "No usable value was extracted from: "
                + ", ".join(missing_docs)
                + ". This is not proof of a mismatch.",
                [
                    f"{d}: extractor returned {'; '.join(unusable.get(d, ['nothing']))}"
                    for d in missing_docs
                ],
                "Check the source pages of the listed documents.",
                repr(sorted(missing_docs)),
            )

        for doc in docs_with:  # one document giving two different values
            in_doc = [c for c in clusters if any(r["doc"] == doc for r in c)]
            if len(in_doc) > 1:
                add(
                    "X-DOC-CONFLICT",
                    canonical,
                    "Conflicting values within one document",
                    "Review",
                    "Single document",
                    [doc],
                    f"{doc} contains different values for {canonical}: "
                    + " | ".join(
                        _format_core(canonical, c[0]["canon"]) for c in in_doc
                    ),
                    [evidence_of(r) for c in in_doc for r in c if r["doc"] == doc],
                    "Inspect the document; both values are kept as evidence.",
                    f"{doc}|{[repr(c[0]['canon']) for c in in_doc]}",
                )

        for doc in missing_docs:  # per-document finding, independent of comparison
            action = "Locate the field in the original document and verify OCR/wording."
            if canonical == "Co-borrower name":
                action += " If the loan has no co-borrower, record that with a comment."
            add(
                "DOC",
                canonical,
                "Field not extracted in document",
                "Review",
                "Single document",
                [doc],
                f"No usable {canonical} was extracted from {doc}. "
                "This does not show the field is absent.",
                [
                    f"{doc}: extractor returned {'; '.join(unusable.get(doc, ['nothing']))}"
                ],
                action,
                doc,
            )

    if isinstance(scan_report, pd.DataFrame) and {"Document", "Scan status"}.issubset(
        scan_report.columns
    ):
        for _, row in scan_report.iterrows():
            status = str(row.get("Scan status", ""))
            if re.search(r"needs review|error|rejected|fail", status, re.IGNORECASE):
                doc = str(row.get("Document", ""))
                add(
                    "DOC",
                    "Document scan quality",
                    "Needs manual review",
                    "Review",
                    "Single document",
                    [doc],
                    status[:300],
                    [f"{doc}: {status[:200]}"],
                    "Inspect the original document; extracted values may be incomplete.",
                    doc,
                )

    if not findings:
        add(
            "X-DOC",
            "No comparable fields",
            "No comparisons available",
            "Info",
            "Cross-document",
            [],
            "The current extraction did not provide any comparable fields.",
            [],
            "Scan the loan documents.",
            "empty",
        )

    frame = pd.DataFrame(findings, columns=_FINDING_COLUMNS)
    return frame.drop_duplicates(subset="Rule", keep="first").reset_index(drop=True)


def run_cross_document_consistency_checks():
    """Rebuild audit findings from the current extraction report (session state)."""
    st.session_state.pop("audit_findings", None)
    st.session_state["audit_findings"] = compute_cross_document_findings(
        st.session_state.get("extraction_report"),
        st.session_state.get("scan_report"),
    )
    st.session_state["_heron_cross_doc_checks_run"] = True


APP_ROOT = Path(__file__).resolve().parent
FOLDER_JOB_DIR = APP_ROOT / "data" / "folder_scans"


def _browse_folder_dialog(initial: str) -> str | None:
    """Open the native Windows folder dialog in a short-lived helper process (never blocks the server)."""
    script = (
        "import sys, tkinter as tk\n"
        "from tkinter import filedialog\n"
        "root = tk.Tk(); root.withdraw(); root.attributes('-topmost', True)\n"
        "picked = filedialog.askdirectory(initialdir=sys.argv[1] or None, title='Select a folder to audit')\n"
        "root.destroy(); print(picked or '')\n"
    )
    try:
        result = subprocess.run([sys.executable, "-c", script, initial], capture_output=True, text=True, timeout=300)
    except (OSError, subprocess.TimeoutExpired):
        return None
    picked = result.stdout.strip()
    return picked or None


def _folder_scan_principal(user: dict):
    from src.security.rbac import OrgLevel, Principal, UserRole
    try:
        return Principal(user_id=user["user_id"], role=UserRole(user["role"]),
                         org_level=OrgLevel(user["org_level"]), org_unit_id=user["org_unit_id"],
                         username=user.get("username", ""))
    except Exception:
        return None


def _folder_job_counts(job: dict) -> dict:
    files = job["files"]
    to_scan = [f for f in files if f["discovery_status"] == "Supported" and not f.get("duplicate_of")]
    done = [f for f in to_scan if f["scan_status"] in ("SCANNED", "FAILED")]
    return {
        "to_scan": len(to_scan),
        "processed": len(done),
        "successful": sum(f["scan_status"] == "SCANNED" for f in to_scan),
        "failed": sum(f["scan_status"] == "FAILED" for f in to_scan),
        "pending": sum(f["scan_status"] == "PENDING" for f in to_scan),
    }


def render_scan_folder_tab():
    """Local Folder Audit: browse, preview, scan in batches with live progress, and download reports."""
    from datetime import datetime
    from src.folder_scan.discovery import discover
    from src.folder_scan.jobs import JobStore
    from src.folder_scan.policy import PolicyError, parse_roots, validate_folder
    from src.folder_scan.reports import summarise, to_csv, to_pdf, to_xlsx
    from src.folder_scan.runner import run_batches
    from src.monitoring.inventory import env as env_setting
    from src.security.rbac import Permission, has_permission

    st.markdown("#### Local folder audit")
    st.caption(
        "Demonstration source: audits documents in a folder on this computer. Source files are read "
        "only and are never changed. No SFTP connection is needed."
    )
    user = st.session_state.get("_heron_authenticated_user") or {}
    principal = _folder_scan_principal(user)
    is_admin = DEV_MODE or (principal is not None and has_permission(principal, Permission.SYSTEM_ADMIN))
    roots = parse_roots(env_setting("HERON_SCAN_ROOTS"))
    if not roots:
        if is_admin:
            st.warning(
                "Folder scanning is not configured. Set HERON_SCAN_ROOTS in the application settings to the "
                "permitted folders (separate several with semicolons), then restart the application."
            )
        else:
            st.info("Folder scanning is not set up yet. Contact your administrator to enable it.")
        return

    permitted = (principal is not None and has_permission(principal, Permission.UPLOAD_DOCUMENT)) or DEV_MODE
    if not permitted:
        st.error("Your role does not allow document uploads, so folder scanning is not available to you.")
        return
    requested_by = principal.user_id if principal else (user.get("username") or "local-development")

    st.session_state.setdefault("_folder_scan_path", str(roots[0]))
    st.session_state.setdefault("_folder_scan_recursive", True)

    def _forget_preview():
        for key in ("_folder_scan_preview", "_folder_scan_reports"):
            st.session_state.pop(key, None)

    if st.button("Browse Folder", key="folder_browse"):
        picked = _browse_folder_dialog(st.session_state["_folder_scan_path"])
        if picked:
            st.session_state["_folder_scan_path"] = picked
            _forget_preview()
        else:
            st.info("No folder was selected.")
    st.text_input("Selected folder", key="_folder_scan_path", on_change=_forget_preview)
    st.checkbox("Include subfolders", key="_folder_scan_recursive", on_change=_forget_preview)

    if st.button("Preview Files", key="folder_preview"):
        try:
            folder = validate_folder(st.session_state["_folder_scan_path"], roots, APP_ROOT)
            records, summary = discover(
                folder, supported_extensions=set(SUPPORTED_DOCUMENTS),
                recursive=bool(st.session_state["_folder_scan_recursive"]))
            st.session_state["_folder_scan_preview"] = {
                "folder": str(folder), "recursive": bool(st.session_state["_folder_scan_recursive"]),
                "records": [r.as_dict() for r in records], "summary": summary}
            st.session_state.pop("_folder_scan_job_id", None)
            st.session_state.pop("_folder_scan_reports", None)
        except PolicyError as exc:
            st.error(str(exc))
        except ValueError as exc:
            st.error(str(exc))
        except OSError:
            st.error("The folder could not be read. Check its permissions.")

    preview = st.session_state.get("_folder_scan_preview")
    if preview:
        s = preview["summary"]
        cols = st.columns(4)
        cols[0].metric("Files found", s["files_found"])
        cols[1].metric("Supported", s["supported"])
        cols[2].metric("Unsupported", s["unsupported"])
        cols[3].metric("Unreadable", s["unreadable"])
        cols = st.columns(3)
        cols[0].metric("Empty", s["empty"])
        cols[1].metric("Duplicates (not scanned again)", s["duplicates"])
        cols[2].metric("To scan", s["to_scan"])
        st.dataframe(
            [{"File": r["relative_path"], "Type": r["extension"], "Size (bytes)": r["size_bytes"],
              "Modified": r["modified"], "Discovery": r["discovery_status"],
              "Duplicate of": r["duplicate_of"]} for r in preview["records"][:500]],
            use_container_width=True, hide_index=True)
        if len(preview["records"]) > 500:
            st.caption(f"Showing the first 500 of {len(preview['records'])} files.")
        if st.button("Start Folder Scan", type="primary", key="folder_start", disabled=s["to_scan"] == 0):
            store = JobStore(FOLDER_JOB_DIR)
            from src.folder_scan.discovery import FileRecord
            records = [FileRecord(**r) for r in preview["records"]]
            job = store.create(folder=preview["folder"], recursive=preview["recursive"],
                               requested_by=requested_by, records=records, summary=s)
            st.session_state["_folder_scan_job_id"] = job["job_id"]
            st.session_state.pop("_folder_scan_reports", None)
            _run_folder_job(store, job, requested_by)

    job_id = st.session_state.get("_folder_scan_job_id")
    if job_id:
        store = JobStore(FOLDER_JOB_DIR)
        job = store.load(job_id)
        counts = _folder_job_counts(job)
        st.markdown("#### Scan progress")
        st.caption(f"Job {job['job_id']} · status {job['status']} · saved after every batch")
        share = counts["processed"] / counts["to_scan"] if counts["to_scan"] else 1.0
        st.progress(share, text=f"Processed {counts['processed']} / {counts['to_scan']}")
        cols = st.columns(3)
        cols[0].metric("Successful", counts["successful"])
        cols[1].metric("Failed", counts["failed"])
        cols[2].metric("Waiting", counts["pending"])
        if counts["pending"] and job["status"] != "RUNNING":
            if st.button("Resume scan", key="folder_resume"):
                _run_folder_job(store, job, requested_by)
        if counts["failed"] and job["status"] != "RUNNING":
            if st.button("Retry failed files", key="folder_retry"):
                JobStore.requeue_failed(job)
                _run_folder_job(store, job, requested_by)

        st.markdown("#### Audit report")
        if st.button("Generate Audit Report", key="folder_report", type="primary"):
            stats, _ = summarise(job)
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            st.session_state["_folder_scan_reports"] = {
                "job_id": job["job_id"], "stats": stats,
                "pdf": to_pdf(job), "xlsx": to_xlsx(job), "csv": to_csv(job), "stamp": stamp}
        reports = st.session_state.get("_folder_scan_reports")
        if reports and reports["job_id"] == job["job_id"]:
            st.json(reports["stats"], expanded=False)
            d1, d2, d3 = st.columns(3)
            d1.download_button("Download PDF summary", reports["pdf"], f"folder_audit_{reports['stamp']}.pdf",
                               mime="application/pdf", key="folder_dl_pdf", on_click="ignore")
            d2.download_button("Download Excel report", reports["xlsx"], f"folder_audit_{reports['stamp']}.xlsx",
                               mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                               key="folder_dl_xlsx", on_click="ignore")
            d3.download_button("Download CSV details", reports["csv"], f"folder_audit_{reports['stamp']}.csv",
                               mime="text/csv", key="folder_dl_csv", on_click="ignore")

    past = JobStore(FOLDER_JOB_DIR).list_jobs()
    if past:
        with st.expander("Scan job history"):
            st.dataframe(past[:50], use_container_width=True, hide_index=True)


def _run_folder_job(store, job: dict, requested_by: str) -> None:
    from src.folder_scan.runner import run_batches
    progress_box = st.empty()
    bar = st.progress(0.0)

    def _progress(label):
        counts = _folder_job_counts(job)
        share = counts["processed"] / counts["to_scan"] if counts["to_scan"] else 1.0
        bar.progress(min(1.0, share))
        progress_box.caption(
            f"{label} · processed {counts['processed']} / {counts['to_scan']} · "
            f"successful {counts['successful']} · failed {counts['failed']}")

    try:
        with st.spinner("Scanning folder documents in batches..."):
            run_batches(store, job, source_root=Path(job["folder"]), scanner=scan_uploaded_zip,
                        progress=_progress, actor=requested_by)
        st.success(f"Scan {job['status'].lower()}: {_folder_job_counts(job)['processed']} documents processed.")
    except Exception as exc:
        st.error(f"Folder scan stopped ({type(exc).__name__}). Progress is saved; use Resume to continue.")


def render_task_workspace():
    """Render a real task-oriented upload and processing workspace."""
    tasks = {
        "Scan documents": (
            "Scan and identify loan documents",
            "Run OCR, document-type detection, sensitive-data checks and signature indicators on a PDF or ZIP.",
        ),
        "Extract details": (
            "Extract key loan details",
            "Scan documents and review extracted agreement, hypothecation and stamp-paper fields.",
        ),
        "Check signatures": (
            "Review signature evidence",
            "Inspect signature-related indicators found during PDF scanning. This is not digital-signature authentication.",
        ),
        "Audit findings": (
            "Review audit findings",
            "View findings and validation results already produced by your audit workflow.",
        ),
        "Reports & downloads": (
            "Download your reports",
            "Export the scan report, extracted details and available audit workbooks.",
        ),
    }
    task = st.session_state.get("_heron_active_task", "Scan documents")
    if task not in tasks:
        task = "Scan documents"
        st.session_state["_heron_active_task"] = task
    title, description = tasks[task]

    st.markdown(
        '<div class="heron-workspace-kicker">DOCUMENT WORKSPACE</div>',
        unsafe_allow_html=True,
    )
    st.markdown(
        f'<div class="heron-workspace-title">{title}</div><div class="heron-workspace-help">{description}</div>',
        unsafe_allow_html=True,
    )
    tab_upload, tab_folder = st.tabs(["Upload Documents", "Scan Folder"], key="heron_scan_tabs")
    with tab_folder:
        render_scan_folder_tab()
    with tab_upload:
        left, right = st.columns([1.55, 1], gap="large")
        with left:
            st.markdown(
                '<div class="heron-workspace-panel"><div class="heron-workspace-kicker">01 · DOCUMENTS</div><div class="heron-workspace-title">Choose upload method</div><div class="heron-workspace-help">Four supported intake paths: single PDF, ZIP, bulk selection, or SFTP.</div></div>',
                unsafe_allow_html=True,
            )
            upload_method = st.radio(
                "Upload method",
                ["Single Upload", "ZIP Upload", "Bulk Upload", "SFTP Upload"],
                horizontal=True,
                key="heron_upload_method",
            )
            upload = None
            bulk_files = []
            sftp_values = None
            if upload_method == "Single Upload":
                upload = st.file_uploader(
                    "Select one PDF", type=["pdf"], key="heron_single_upload"
                )
                has_upload = upload is not None
            elif upload_method == "ZIP Upload":
                upload = st.file_uploader(
                    "Select one ZIP containing documents",
                    type=["zip"],
                    key="heron_zip_upload",
                )
                has_upload = upload is not None
            elif upload_method == "Bulk Upload":
                bulk_files = st.file_uploader(
                    "Select multiple PDFs and/or ZIP files",
                    type=["pdf", "zip"],
                    accept_multiple_files=True,
                    key="heron_bulk_upload",
                )
                has_upload = bool(bulk_files)
                if bulk_files:
                    st.caption(f"{len(bulk_files)} file(s) selected for a combined batch.")
            else:
                st.caption(
                    "SFTP downloads PDF/ZIP files from the remote folder you specify. Paramiko must be installed."
                )
                host = st.text_input(
                    "SFTP host", key="heron_sftp_host", placeholder="sftp.example.com"
                )
                port = st.number_input(
                    "SFTP port",
                    min_value=1,
                    max_value=65535,
                    value=22,
                    step=1,
                    key="heron_sftp_port",
                )
                username = st.text_input("SFTP username", key="heron_sftp_username")
                password = st.text_input(
                    "SFTP password", type="password", key="heron_sftp_password"
                )
                remote_path = st.text_input(
                    "Remote folder", value="/incoming", key="heron_sftp_remote_path"
                )
                sftp_values = (host, int(port), username, password, remote_path)
                has_upload = bool(host.strip() and username.strip() and remote_path.strip())
            st.caption(
                "Uploads are processed in memory by the existing HeronIDP scanner. SFTP credentials are not written to the audit database."
            )
        with right:
            st.markdown(
                '<div class="heron-workspace-panel"><div class="heron-workspace-kicker">02 · TASK SETTINGS</div>',
                unsafe_allow_html=True,
            )
            st.markdown(
                f'<span class="heron-task-chip">{task}</span>', unsafe_allow_html=True
            )
            if task in {"Scan documents", "Extract details", "Check signatures"}:
                st.write("**Processing**")
                st.caption(
                    "OCR and document classification are applied during scanning. Extracted text is made available for evidence-based Q&A."
                )
                st.write("**Document category filter**")
                categories = [
                    "All document types",
                    "Loan agreement",
                    "Bank statement",
                    "KYC / Identity",
                    "Sanction letter",
                    "Property papers",
                ]
                current = (
                    st.session_state.get("_heron_selected_document_type")
                    or "All document types"
                )
                idx = categories.index(current) if current in categories else 0
                selected = st.selectbox(
                    "Optional category",
                    categories,
                    index=idx,
                    key="heron_workspace_category",
                )
                if selected == "All document types":
                    st.session_state.pop("_heron_selected_document_type", None)
                else:
                    st.session_state["_heron_selected_document_type"] = selected
            elif task == "Audit findings":
                st.write("**Audit output**")
                st.caption(
                    "Findings, audited loans and validation errors are displayed when the audit pipeline has populated them."
                )
            else:
                st.write("**Available exports**")
                st.caption(
                    "Scan CSV, extracted-details CSV and audit Excel/CSV downloads appear with their report sections."
                )
            st.markdown('<div class="heron-workspace-action">', unsafe_allow_html=True)
            if task in {"Scan documents", "Extract details", "Check signatures"}:
                action = {
                    "Scan documents": "Scan documents",
                    "Extract details": "Scan & extract details",
                    "Check signatures": "Scan & review signatures",
                }[task]
                if st.button(
                    action,
                    type="primary",
                    use_container_width=True,
                    key="heron_workspace_run",
                    disabled=not has_upload,
                ):
                    # A new scan creates a new case; resumed-case ID remains stable only for resume/version work.
                    st.session_state.pop("_heron_resumed_case_id", None)
                    import time as _timer

                    _process_started = _timer.perf_counter()
                    _timer_box = st.empty()
                    _progress_box = st.empty()
                    _progress_bar = st.progress(0.0)
                    _last_label = {"text": "Preparing documents"}

                    def _show_scan_progress(label):
                        _last_label["text"] = str(label)
                        _elapsed = _timer.perf_counter() - _process_started
                        _timer_box.info(f"Elapsed time: {_elapsed:.1f} seconds")
                        _progress_box.caption(
                            f"Currently processing: {_last_label['text']}"
                        )
                        # Indeterminate-looking progress: keep it moving without claiming
                        # a percentage complete when OCR duration varies by page.
                        _progress_bar.progress(min(0.95, 0.05 + (_elapsed % 30) / 32))

                    _show_scan_progress("Preparing upload")
                    try:
                        if (
                            upload_method == "Single Upload"
                            and upload is not None
                            or upload_method == "ZIP Upload"
                            and upload is not None
                        ):
                            scan_upload(
                                upload.name,
                                upload.getvalue(),
                                progress_callback=_show_scan_progress,
                            )
                            st.session_state["_heron_last_processed_name"] = upload.name
                        elif upload_method == "Bulk Upload" and bulk_files:
                            _show_scan_progress("Building bulk ZIP")
                            batch_data, item_count = _make_batch_zip(bulk_files)
                            scan_upload(
                                "bulk_upload_batch.zip",
                                batch_data,
                                progress_callback=_show_scan_progress,
                            )
                            st.session_state["_heron_last_processed_name"] = (
                                f"Bulk batch ({len(bulk_files)} uploads; {item_count} items)"
                            )
                        elif upload_method == "SFTP Upload" and sftp_values:
                            _show_scan_progress("Downloading from SFTP")
                            batch_data, downloaded_count, item_count = _sftp_download_batch(
                                *sftp_values
                            )
                            scan_upload(
                                "sftp_download_batch.zip",
                                batch_data,
                                progress_callback=_show_scan_progress,
                            )
                            st.session_state["_heron_last_processed_name"] = (
                                f"SFTP batch ({downloaded_count} files; {item_count} items)"
                            )
                        _total_elapsed = _timer.perf_counter() - _process_started
                        _timer_box.success(f"Completed in {_total_elapsed:.1f} seconds")
                        _progress_box.caption("Processing complete.")
                        _progress_bar.progress(1.0)
                        st.session_state["_heron_last_scan_elapsed_seconds"] = round(
                            _total_elapsed, 1
                        )
                        st.success("Processing completed. Review the results below.")
                    except Exception as exc:
                        _total_elapsed = _timer.perf_counter() - _process_started
                        _timer_box.warning(f"Stopped after {_total_elapsed:.1f} seconds")
                        logger.exception("Upload processing failed")
                        st.error(f"Could not process upload: {exc}")
            elif task == "Audit findings":
                st.info("Open the Findings & Exceptions tab.")
            else:
                st.info("Open the Reports tab.")
            st.markdown("</div></div>", unsafe_allow_html=True)

    # Phase 1 controls: re-run, manual type assignment, and explicit cross-document checks.
    current_report = st.session_state.get("scan_report")
    if current_report is not None and not current_report.empty:
        st.markdown("### Processing controls")
        control_cols = st.columns(3)
        source = st.session_state.get("_heron_source_upload")
        with control_cols[0]:
            if st.button(
                "Re-run OCR & extraction",
                key="heron_rerun_extraction",
                use_container_width=True,
                disabled=not bool(source),
            ):
                with st.spinner(
                    "Re-running OCR and extraction on the retained upload..."
                ):
                    try:
                        scan_upload(source["name"], source["bytes"])
                        st.success(
                            "Re-run completed. Updated scan and extraction reports are below."
                        )
                    except Exception as exc:
                        st.error(f"Re-run failed: {exc}")
        with control_cols[1]:
            if st.button(
                "Run cross-document checks",
                key="heron_run_crossdoc",
                use_container_width=True,
            ):
                run_cross_document_consistency_checks()
                st.success("Cross-document consistency checks completed.")
        with control_cols[2]:
            st.caption(
                "Bulk ZIP uploads are scanned recursively; multiple PDFs can also be selected above."
            )

        st.markdown("#### Manual document-type reassignment")
        st.caption(
            "Edit the detected type below. Changes are session-level overrides and do not alter the source PDF."
        )
        report_for_edit = current_report.copy()
        type_options = sorted(
            set(
                report_for_edit.get("Document type", pd.Series(dtype=str))
                .dropna()
                .astype(str)
            )
            | {
                "Loan agreement",
                "Bank statement",
                "KYC / Identity",
                "Sanction letter",
                "Property / Collateral",
                "Security / Hypothecation",
                "Stamp Paper / e-Stamp",
                "Unknown / review",
                "Other / manual review",
            }
        )
        overrides = st.session_state.get("_heron_doc_type_overrides", {})
        if "Document type" in report_for_edit.columns:
            report_for_edit["Document type"] = report_for_edit.apply(
                lambda row: overrides.get(
                    str(row.get("Document", "")),
                    row.get("Document type", "Unknown / review"),
                ),
                axis=1,
            )
            edited = st.data_editor(
                report_for_edit[
                    [
                        c
                        for c in [
                            "Document",
                            "Document type",
                            "Scan status",
                            "Keyword score",
                        ]
                        if c in report_for_edit.columns
                    ]
                ],
                key="heron_manual_doc_type_editor",
                use_container_width=True,
                hide_index=True,
                column_config={
                    "Document": st.column_config.TextColumn(disabled=True),
                    "Document type": st.column_config.SelectboxColumn(
                        options=type_options, required=True
                    ),
                },
                disabled=[
                    c
                    for c in ["Document", "Scan status", "Keyword score"]
                    if c in report_for_edit.columns
                ],
            )
            if st.button(
                "Save document-type changes",
                key="heron_save_doc_type_overrides",
                type="primary",
            ):
                new_overrides = dict(overrides)
                for _, row in edited.iterrows():
                    doc_name = str(row.get("Document", ""))
                    assigned = str(row.get("Document type", "Unknown / review"))
                    if doc_name:
                        new_overrides[doc_name] = assigned
                st.session_state["_heron_doc_type_overrides"] = new_overrides
                updated_report = current_report.copy()
                updated_report["Document type"] = updated_report["Document"].map(
                    lambda name: new_overrides.get(
                        str(name),
                        current_report.loc[
                            current_report["Document"] == name, "Document type"
                        ].iloc[0],
                    )
                )
                st.session_state["scan_report"] = updated_report
                st.success("Document type overrides saved for this session.")
                st.rerun()

        findings = st.session_state.get("audit_findings")
        if findings is not None and st.session_state.get("_heron_cross_doc_checks_run"):
            st.markdown("#### Cross-document check results")
            st.dataframe(findings, use_container_width=True, hide_index=True)


def render_navigation():
    """Render BharatGen-inspired vertical navigation in Streamlit's sidebar."""
    with st.sidebar:
        st.markdown(
            '<div class="heron-brand"><span class="heron-mark">H</span><span>HeronIDP</span></div>',
            unsafe_allow_html=True,
        )
        st.caption("LOAN AUDIT WORKSPACE")
        st.divider()
        if st.button(
            "⌂  Home",
            key="nav_home_sidebar",
            use_container_width=True,
            on_click=_heron_jump,
            args=("home",),
        ):
            pass
        st.markdown("**Workspace**")
        task_options = [
            "Scan documents",
            "Extract details",
            "Check signatures",
            "Audit findings",
            "Reports & downloads",
        ]
        active_task = st.session_state.get("_heron_active_task", "Scan documents")
        for task_name in task_options:
            is_active = task_name == active_task
            st.button(
                ("●  " if is_active else "   ") + task_name,
                key=f"heron_task_nav_{task_name.lower().replace(' ', '_').replace('&', 'and')}",
                use_container_width=True,
                on_click=_set_active_task,
                args=(task_name,),
            )
        st.divider()
        st.markdown("**Advanced modules**")
        for section_key, label, _width, items in NAV_MENUS:
            clean_label = label.replace(" ▾", "").replace(" ▼", "")
            with st.expander(
                clean_label,
                expanded=st.session_state.get("_heron_active_menu") == section_key,
            ):
                for item_key, title, description, target in items:
                    if item_key == "overview":
                        callback = _open_overview_inline
                        args = ()
                    else:
                        callback = _open_menu_dialog
                        args = (section_key, item_key, title, description)
                    st.button(
                        title,
                        key=f"heron_sidebar_{section_key}_{item_key}",
                        use_container_width=True,
                        on_click=callback,
                        args=args,
                    )
        st.markdown("**System**")
        _status_class, status_label = check_hardware()
        st.caption(status_label)

    render_inline_overview()


def scroll_to_pending_target():
    """Scroll to a section selected through the Home button."""
    target = st.session_state.pop("_heron_scroll_target", None)
    if not target:
        return
    components.html(
        f"""
        <script>
        (() => {{
          const targetId = {json.dumps(target)};
          let attempts = 0;
          const timer = setInterval(() => {{
            attempts += 1;
            try {{
              const el = window.parent.document.getElementById(targetId);
              if (el) {{
                el.scrollIntoView({{behavior: "smooth", block: "start"}});
                clearInterval(timer);
              }}
            }} catch (e) {{}}
            if (attempts >= 30) clearInterval(timer);
          }}, 100);
        }})();
        </script>
        """,
        height=0,
    )


# ---------------------------------------------------------------------------
# Document scanning (ZIP kept in memory; nothing is extracted to disk)
# ---------------------------------------------------------------------------






def get_tesseract_status():
    """Return a readable status and version for the application health panel."""
    executable = find_tesseract_executable()
    if not executable:
        return False, "Tesseract not installed or not found", None
    try:
        result = subprocess.run(
            [executable, "--version"],
            capture_output=True,
            text=True,
            timeout=8,
            check=False,
        )
        version = (result.stdout or result.stderr).splitlines()[0].strip()
        if result.returncode == 0:
            return True, "OCR engine ready", version
        return False, "Tesseract executable found, but version check failed", version
    except Exception as exc:
        return False, f"Tesseract check failed: {exc}", None




def render_tesseract_status():
    """Show real OCR engine availability in the app."""
    ready, status, version = get_tesseract_status()
    with st.expander("OCR engine status / Tesseract", expanded=not ready):
        if ready:
            st.success(f"{status}: {version}")
            st.caption(f"Executable: {find_tesseract_executable()}")
        else:
            st.warning(status)
            st.markdown(
                "Install Tesseract on the Windows computer running HeronIDP, "
                "then restart the Streamlit process. Tesseract is the lightweight "
                "local OCR engine; PaddleOCR is an optional stronger fallback for "
                "complex scanned layouts. Native PDF text is extracted first."
            )
            st.code(
                "winget install --id UB-Mannheim.TesseractOCR -e",
                language="powershell",
            )
            st.caption(
                "After installation, verify with `tesseract --version`. "
                "If it is installed in a nonstandard folder, set TESSERACT_CMD "
                "to the full path of tesseract.exe. Install PaddleOCR in the same "
                "Python environment for the automatic Paddle-first scanned-page "
                "fallback. Set HERON_OCR_ENGINE=auto, paddle, or tesseract."
            )
            st.code("pip install paddleocr paddlepaddle", language="bash")
            st.code("set HERON_OCR_ENGINE=auto", language="powershell")




# OCR_ENGINE: auto (PaddleOCR then Tesseract), paddle, or tesseract.
# Native PDF text is always extracted first; OCR is only run on image/low-text pages.
EXTRACTION_PIPELINE_NOTE = "Native PDF text first; OCR scanned/low-text pages; then label-aware field extraction with page references."
if OCR_ENGINE not in {"auto", "paddle", "tesseract"}:
    OCR_ENGINE = "auto"




















def scan_uploaded_zip(zip_bytes, details=None, pdf_files=None, progress_callback=None):
    """Scan every supported document in the ZIP and return a DataFrame report.

    If `details` is a list, extracted fields and signature rows are added to it.
    """
    if len(zip_bytes) > MAX_ZIP_BYTES:
        raise ValueError("ZIP is larger than the 100 MB scan limit.")
    # Reject traversal, symlinks, nested/encrypted archives and zip bombs up front.
    hh.validate_zip(zip_bytes)

    results = []
    extracted_documents = {}
    total_unpacked = 0

    with zipfile.ZipFile(BytesIO(zip_bytes)) as archive:
        entries = [entry for entry in archive.infolist() if not entry.is_dir()]
        if len(entries) > MAX_ZIP_FILES:
            raise ValueError(f"ZIP contains more than {MAX_ZIP_FILES} files.")

        supported_entries = [e for e in entries if not e.is_dir()]
        total_entries = len(supported_entries)
        for entry_index, entry in enumerate(entries, 1):
            archive_path = Path(entry.filename)
            if progress_callback:
                progress_callback(
                    f"File {entry_index}/{total_entries}: {Path(entry.filename).name}"
                )

            if (
                archive_path.is_absolute()
                or ".." in archive_path.parts
                or entry.filename.startswith(("/", "\\"))
            ):
                results.append(
                    {
                        "Document": entry.filename,
                        "Scan status": "Rejected unsafe archive path",
                    }
                )
                continue

            # ZIP symlink entries are never followed or written to disk.
            if ((entry.external_attr >> 16) & 0o170000) == 0o120000:
                results.append(
                    {
                        "Document": entry.filename,
                        "Scan status": "Rejected symbolic link",
                    }
                )
                continue

            total_unpacked += entry.file_size
            if total_unpacked > MAX_UNPACKED_BYTES:
                raise ValueError("ZIP expands beyond the 500 MB scan limit.")

            if archive_path.suffix.lower() not in SUPPORTED_DOCUMENTS:
                results.append(
                    {
                        "Document": entry.filename,
                        "Scan status": "Skipped unsupported file",
                        "Document type": "Not scanned",
                        "Data classification": "Not scanned",
                        "OCR status": "Unsupported file type",
                        "YOLO results": "Not applicable",
                        "OCR character count": 0,
                    }
                )
                continue

            try:
                content = hh.read_zip_entry_bounded(archive, entry)

                def _entry_progress(page_label):
                    if progress_callback:
                        progress_callback(f"File {entry_index}/{total_entries} · {page_label}")

                outcome = analyse_document(
                    entry.filename, content, progress_callback=_entry_progress
                )
                if outcome["encrypted"]:
                    results.append(outcome["row"])
                    continue
                if pdf_files is not None and entry.filename.lower().endswith(".pdf"):
                    pdf_files[entry.filename] = content
                if details is not None:
                    details.extend(outcome["details"])
                if outcome["text"].strip():
                    # Keep full extracted text server-side for evidence-based Q&A.
                    extracted_documents[entry.filename] = outcome["text"][:2_000_000]
                results.append(outcome["row"])
            except Exception as exc:
                logger.exception("Scan failed for %s", entry.filename)
                results.append(
                    {
                        "Document": entry.filename,
                        "Scan status": f"Scan error: {exc}",
                    }
                )

    st.session_state["qa_documents"] = extracted_documents
    st.session_state["qa_document_count"] = len(extracted_documents)
    return pd.DataFrame(results)


def scan_upload(filename, data, progress_callback=None):
    """Scan a ZIP or a single PDF and store the results in the session."""
    _clear_case_state()
    # Retain the source payload in session memory so the user can re-run OCR/extraction.
    st.session_state["_heron_source_upload"] = {"name": filename, "bytes": data}
    if filename.lower().endswith(".pdf"):
        # Wrap one PDF in an in-memory ZIP so the same scanner and limits apply.
        buffer = BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr(filename, data)
        data = buffer.getvalue()

    details = []
    pdf_files = {}
    st.session_state["scan_report"] = scan_uploaded_zip(
        data, details, pdf_files, progress_callback=progress_callback
    )
    st.session_state["scan_pdfs"] = pdf_files
    st.session_state.pop("page_images", None)
    st.session_state.pop("page_viewer_document", None)
    extraction_columns = [
        "Document",
        "Field",
        "Value",
        "Page",
        "Review",
        "Evidence",
        "Confidence",
        "Method",
    ]
    st.session_state["extraction_report"] = pd.DataFrame(details)
    for column in extraction_columns:
        if column not in st.session_state["extraction_report"].columns:
            st.session_state["extraction_report"][column] = None
    st.session_state["extraction_report"] = st.session_state["extraction_report"][
        extraction_columns
    ]
    st.session_state["extraction_report"]["Page"] = st.session_state[
        "extraction_report"
    ]["Page"].astype("string")
    # Answers from an earlier batch must not be shown against the new one.
    st.session_state.pop("document_qa_results", None)
    st.session_state.pop("document_qa_last_question", None)

    # Generate initial automated findings after extraction.
    try:
        run_cross_document_consistency_checks()
        st.session_state["_heron_cross_doc_checks_run"] = True
    except Exception:
        logger.exception("Automatic audit finding generation failed")


def render_extraction_report():
    extraction = st.session_state.get("extraction_report")
    if extraction is None or extraction.empty:
        st.info("Scan a PDF or ZIP to see extracted key fields here.")
        return
    st.subheader("Extracted details & audit evidence")
    st.caption(
        "Evidence is a short source-text excerpt. Confidence is a rule-based triage score, not a calibrated probability. Verify material fields against the original page."
    )
    st.dataframe(extraction, use_container_width=True)
    st.download_button(
        "Download extracted details CSV",
        hh.sanitize_frame(extraction).to_csv(index=False).encode("utf-8-sig"),
        "extracted_details.csv",
        "text/csv",
        key="download_extraction",
    )


def render_signature_report():
    """Show document-level classification and detailed evidence rows."""
    report = st.session_state.get("scan_report")
    if report is None:
        st.info("Scan a PDF or ZIP to review signature indicators.")
        return
    columns = [
        c
        for c in ["Document", "Document type", "Signature status"]
        if c in report.columns
    ]
    if "Signature status" in columns:
        st.dataframe(report[columns], use_container_width=True, hide_index=True)
    extraction = st.session_state.get("extraction_report")
    if (
        extraction is not None
        and not extraction.empty
        and "Field" in extraction.columns
    ):
        signature_fields = extraction[
            extraction["Field"]
            .astype(str)
            .str.contains(
                r"signature|execution|ink|stamp annotation|vector|raster image|scanned pages|blank signature",
                case=False,
                regex=True,
                na=False,
            )
        ]
        if not signature_fields.empty:
            st.markdown("#### Signature classification evidence")
            evidence_cols = [
                c
                for c in [
                    "Document",
                    "Field",
                    "Value",
                    "Page",
                    "Evidence",
                    "Confidence",
                    "Method",
                ]
                if c in signature_fields.columns
            ]
            st.dataframe(
                signature_fields[evidence_cols],
                use_container_width=True,
                hide_index=True,
            )
    st.caption(
        "Automated evidence is triage only. It does not authenticate signer identity, consent, or certificate validity. Always inspect the cited page before accepting a signature."
    )


def render_page_images(content):
    """Return one PNG per page."""
    import fitz

    with fitz.open(stream=content, filetype="pdf") as pdf:
        if len(pdf) > MAX_PDF_PAGES:
            raise ValueError(f"PDF over {MAX_PDF_PAGES}-page limit")
        return [
            page.get_pixmap(matrix=fitz.Matrix(1.4, 1.4), alpha=False).tobytes("png")
            for page in pdf
        ]


# ---------------------------------------------------------------------------
# Phase 2-4: Interactive review, field decisions, workflow and audit history
# ---------------------------------------------------------------------------








def _case_owner_scope() -> str:
    """Short, stable per-user token so two users never share a derived case ID."""
    try:
        actor = _authenticated_identity()[0]
    except Exception:
        actor = ""
    return hashlib.sha256(str(actor).strip().casefold().encode("utf-8")).hexdigest()[:8]


def _workflow_case_id():
    resumed_case_id = st.session_state.get("_heron_resumed_case_id")
    if resumed_case_id:
        return str(resumed_case_id)
    scope = _case_owner_scope()
    pdf_map = st.session_state.get("scan_pdfs") or {}
    if not pdf_map:
        return f"current-session-{scope}"
    names = sorted(pdf_map.keys())
    content_fingerprints = []
    for name in names:
        payload = pdf_map.get(name, b"")
        if isinstance(payload, str):
            payload = payload.encode("utf-8")
        content_fingerprints.append(hashlib.sha256(payload).hexdigest())
    material = (
        scope
        + "|"
        + "|".join(names)
        + "|"
        + "|".join(content_fingerprints)
        + "|"
        + str(st.session_state.get("_heron_last_processed_name", ""))
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()[:20]


def _workflow_event(conn, case_id, actor, action, details=""):
    import json
    from datetime import datetime
    from uuid import uuid4

    event_details = {
        "case_id": str(case_id),
        "description": str(details)[:4000],
        "source": "heronidp_workflow",
    }

    conn.execute(
        """
        INSERT INTO audit_events (
            event_id,
            actor_id,
            action,
            resource_type,
            resource_id,
            outcome,
            correlation_id,
            details,
            created_at
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s::json, %s)
        """,
        (
            str(uuid4()),
            str(actor or "system"),
            str(action),
            "loan_case",
            str(case_id),
            "success",
            str(uuid4()),
            json.dumps(event_details),
            datetime.now(UTC),
        ),
    )


def _ensure_workflow_case(conn, case_id, case_name, actor):
    from datetime import datetime

    now = datetime.now(UTC).isoformat(timespec="seconds")
    exists = conn.execute(
        "SELECT case_id FROM audit_cases WHERE case_id=?", (case_id,)
    ).fetchone()
    if not exists:
        conn.execute(
            "INSERT INTO audit_cases(case_id,case_name,status,maker,checker,created_at,updated_at,decision_note) VALUES(?,?,?,?,?,?,?,?)",
            (case_id, case_name, "Draft", actor, "", now, now, ""),
        )
        _workflow_event(conn, case_id, actor, "Case created", case_name)
        conn.commit()


def _authenticated_identity():
    user = st.session_state.get("_heron_authenticated_user") or {}
    if not isinstance(user, dict):
        user = {}
    name = (
        user.get("username")
        or user.get("preferred_username")
        or user.get("email")
        or user.get("sub")
        or "unknown-user"
    )
    role_values = []
    for key in ("roles", "role", "groups", "realm_access"):
        value = user.get(key)
        if isinstance(value, dict):
            value = value.get("roles", [])
        if isinstance(value, (list, tuple, set)):
            role_values.extend(str(x).lower() for x in value)
        elif value:
            role_values.append(str(value).lower())
    role_text = " ".join(role_values)
    role_set = {role.strip("/") for role in role_values}
    is_checker = bool(
        role_set & {"checker", "auditor_approver", "audit-approver", "admin"}
    )
    is_maker = bool(role_set & {"maker", "auditor", "audit-user", "admin"})
    if DEV_MODE:
        # Local development has no trusted identity/role provider; approval is deliberately disabled.
        is_checker = False
        is_maker = True
    return str(name), is_maker, is_checker, role_text


def _case_snapshot_payload():
    payload = {}
    for key in (
        "scan_report",
        "extraction_report",
        "audit_findings",
        "audit_loans",
        "validation_errors",
        "signature_report",
    ):
        value = st.session_state.get(key)
        if isinstance(value, pd.DataFrame):
            payload[key] = {
                "columns": list(value.columns),
                "records": value.fillna("").to_dict(orient="records"),
            }
    payload["last_processed_name"] = str(
        st.session_state.get("_heron_last_processed_name", "Loan document set")
    )
    return payload


def _persist_case_snapshot(conn, case_id):
    import json
    from datetime import datetime

    if not _case_editable(conn, case_id):
        return
    pdf_map = st.session_state.get("scan_pdfs") or {}
    # Skip the write when nothing changed since this session last saved (the Overview tab calls this on every rerun).
    fingerprint = hashlib.sha256(
        json.dumps(
            {
                "documents": sorted(
                    hashlib.sha256(
                        v.encode("utf-8") if isinstance(v, str) else v
                    ).hexdigest()
                    + "|"
                    + str(k)
                    for k, v in pdf_map.items()
                ),
                "snapshot": _case_snapshot_payload(),
                "qa": st.session_state.get("qa_documents"),
            },
            sort_keys=True,
            default=str,
        ).encode("utf-8")
    ).hexdigest()
    last_saved = (st.session_state.get("_heron_persisted") or {}).get(case_id)
    current = conn.execute(
        "SELECT updated_at FROM audit_cases WHERE case_id=?", (case_id,)
    ).fetchone()
    if last_saved and current and last_saved == (fingerprint, current[0]):
        return
    docs = []
    case_dir = _data_dir() / "heronidp_case_files" / case_id
    case_dir.mkdir(parents=True, exist_ok=True)
    for name, payload in pdf_map.items():
        if isinstance(payload, str):
            payload = payload.encode("utf-8")
        safe_name = (
            re.sub(r"[^A-Za-z0-9._-]+", "_", Path(str(name)).name)[:160]
            or "document.pdf"
        )
        stored_name = hashlib.sha256(payload).hexdigest()[:12] + "_" + safe_name
        try:
            stored_path = case_dir / stored_name
            stored_path.write_bytes(_protect_upload(payload))
            content_hash = hashlib.sha256(payload).hexdigest()
            docs.append(
                {
                    "name": str(name),
                    "stored_name": stored_name,
                    "bytes": len(payload),
                    "sha256": content_hash,
                }
            )
            try:
                actor_name = _authenticated_identity()[0]
                conn.execute(
                    """
                    INSERT INTO case_document_versions
                    (case_id, document_name, content_hash, stored_path,
                     uploaded_by, uploaded_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT (case_id, document_name, content_hash)
                    DO NOTHING
                    """,
                    (
                        case_id,
                        str(name),
                        content_hash,
                        str(stored_path),
                        actor_name,
                        datetime.now(UTC).isoformat(timespec="seconds"),
                    ),
                )

            except Exception:
                logger.exception("Could not record document version")
        except Exception:
            logger.exception("Could not persist case document %s", name)
    snapshot = _case_snapshot_payload()
    loan_reference = ""
    borrower_masked = ""
    extraction = st.session_state.get("extraction_report")
    if isinstance(extraction, pd.DataFrame) and {"Field", "Value"}.issubset(
        extraction.columns
    ):
        for _, field_row in extraction.iterrows():
            field_label = str(field_row.get("Field", "")).lower()
            field_value = str(field_row.get("Value", "")).strip()
            if field_value.lower() in {
                "",
                "nan",
                "none",
                "n/a",
                "unknown",
            } or field_value.lower().startswith(
                ("not found", "not detected", "not applicable", "not separately")
            ):
                continue
            if (
                not loan_reference
                and any(
                    t in field_label
                    for t in (
                        "loan number",
                        "loan account",
                        "application number",
                        "loan reference",
                    )
                )
                and field_value
            ):
                loan_reference = field_value[:80]
            if (
                not borrower_masked
                and any(
                    t in field_label
                    for t in ("borrower name", "applicant name", "customer name")
                )
                and field_value
            ):
                words = field_value.split()
                borrower_masked = (
                    " ".join((w[:1] + "•" * max(1, len(w) - 1)) for w in words)
                )[:80]
    if st.session_state.get("qa_documents"):
        snapshot["qa_documents"] = st.session_state["qa_documents"]
    try:  # keep earlier results that this session has not regenerated
        snapshot = {**_load_snapshot(conn, case_id), **snapshot}
    except Exception:
        logger.exception("Could not read the earlier snapshot")
        return
    snapshot["loan_reference"] = loan_reference
    snapshot["borrower_masked"] = borrower_masked
    counts = {
        "critical_count": 0,
        "major_count": 0,
        "review_count": 0,
        "ocr_failure_count": 0,
    }
    findings = st.session_state.get("audit_findings")
    if isinstance(findings, pd.DataFrame) and not findings.empty:
        sev_col = next(
            (c for c in findings.columns if "severity" in str(c).lower()), None
        )
        status_col = next(
            (
                c
                for c in findings.columns
                if any(t in str(c).lower() for t in ("status", "decision", "review"))
            ),
            None,
        )
        if sev_col:
            sev = findings[sev_col].astype(str).str.lower()
            counts["critical_count"] = int(sev.str.contains("critical").sum())
            counts["major_count"] = int(sev.str.contains("major").sum())
        if status_col:
            counts["review_count"] = int(
                (
                    ~findings[status_col]
                    .astype(str)
                    .str.lower()
                    .isin(["resolved", "verified", "closed"])
                ).sum()
            )
        else:
            counts["review_count"] = len(findings)
    scan = st.session_state.get("scan_report")
    if isinstance(scan, pd.DataFrame) and not scan.empty:
        status_col = next((c for c in scan.columns if "status" in str(c).lower()), None)
        if status_col:
            counts["ocr_failure_count"] = int(
                scan[status_col]
                .astype(str)
                .str.lower()
                .str.contains("fail|error")
                .sum()
            )
    saved_at = datetime.now(UTC).isoformat(timespec="seconds")
    conn.execute(
        "UPDATE audit_cases SET documents_json=?,snapshot_json=?,critical_count=?,major_count=?,review_count=?,ocr_failure_count=?,loan_reference=?,borrower_masked=?,updated_at=? WHERE case_id=?",
        (
            json.dumps(docs, ensure_ascii=False),
            _protect_text(json.dumps(snapshot, ensure_ascii=False, default=str)),
            counts["critical_count"],
            counts["major_count"],
            counts["review_count"],
            counts["ocr_failure_count"],
            loan_reference,
            borrower_masked,
            saved_at,
            case_id,
        ),
    )
    conn.commit()
    st.session_state.setdefault("_heron_persisted", {})[case_id] = (
        fingerprint,
        saved_at,
    )


def _restore_case(conn, case_id):
    row = conn.execute(
        "SELECT 1 FROM audit_cases WHERE case_id=?", (case_id,)
    ).fetchone()
    if not row or not can_view_case(conn, case_id):
        return False
    try:  # read everything before touching the current session
        documents, problems = _read_case_documents(conn, case_id)
        snapshot = _load_snapshot(conn, case_id)
    except Exception:
        logger.exception("Could not restore case")
        return False
    if problems:
        logger.error("Case restore refused: %d stored file problem(s)", len(problems))
        return False
    _clear_case_state()
    st.session_state["scan_pdfs"] = documents
    _apply_snapshot(snapshot)
    st.session_state["_heron_last_processed_name"] = snapshot.get(
        "last_processed_name", "Loan document set"
    )
    st.session_state["_heron_resumed_case_id"] = case_id
    st.session_state["_heron_active_task"] = "Audit findings"
    return True


def render_audit_progress(case_id, conn):
    extraction = st.session_state.get("extraction_report")
    scan = st.session_state.get("scan_report")
    reviews = conn.execute(
        "SELECT decision,severity,waiver_justification FROM field_reviews WHERE case_id=?",
        (case_id,),
    ).fetchall()
    total_fields = len(extraction) if isinstance(extraction, pd.DataFrame) else 0
    verified_fields = sum(
        1 for r in reviews if str(r[0]).lower() in {"verified", "not applicable"}
    )
    waiver_ok = all(
        str(r[2] or "").strip() for r in reviews if str(r[0]).lower() == "waived"
    )
    docs_ok = bool(st.session_state.get("scan_pdfs"))
    ocr_ok = (
        isinstance(scan, pd.DataFrame)
        and not scan.empty
        and not scan.astype(str)
        .apply(
            lambda col: col.str.contains(
                "OCR failed|processing error", case=False, na=False
            )
        )
        .any()
        .any()
    )
    fields_ok = total_fields > 0
    fields_verified = total_fields > 0 and verified_fields >= total_fields
    sig_ok = False
    if isinstance(extraction, pd.DataFrame) and {"Document", "Field", "Value"}.issubset(
        extraction.columns
    ):
        sig_rows = extraction[
            extraction["Field"]
            .astype(str)
            .str.contains(
                r"signature|execution|ink|stamp|vector|raster image|blank signature",
                case=False,
                regex=True,
                na=False,
            )
        ]
        if not sig_rows.empty:
            decisions = []
            for _, sig_row in sig_rows.iterrows():
                sig_key = _review_key(
                    sig_row.get("Document", ""),
                    sig_row.get("Field", ""),
                    sig_row.get("Page", ""),
                    sig_row.get("Value", ""),
                )
                saved_sig = conn.execute(
                    "SELECT decision FROM field_reviews WHERE case_id=? AND review_key=?",
                    (case_id, sig_key),
                ).fetchone()
                decisions.append(str(saved_sig[0]).lower() if saved_sig else "pending")
            sig_ok = all(
                d in {"verified", "waived", "not applicable"} for d in decisions
            )
    cross_ok = isinstance(st.session_state.get("audit_findings"), pd.DataFrame)
    exceptions_ok = (
        bool(reviews)
        and all(
            str(r[0]).lower() in {"verified", "waived", "not applicable"}
            for r in reviews
        )
        and waiver_ok
    )
    case = conn.execute(
        "SELECT status FROM audit_cases WHERE case_id=?", (case_id,)
    ).fetchone()
    checker_ok = bool(case and case[0] == "Approved")
    steps = [
        ("Documents uploaded", docs_ok),
        ("OCR completed / checked", ocr_ok),
        ("Required fields extracted", fields_ok),
        ("Fields verified", fields_verified),
        ("Signature review completed", sig_ok),
        ("Cross-document checks run", cross_ok),
        ("Exceptions resolved / waived", exceptions_ok),
        ("Checker approval completed", checker_ok),
    ]
    completed = sum(done for _, done in steps)
    st.markdown("#### Audit progress")
    st.progress(
        completed / len(steps),
        text=f"{completed} of {len(steps)} workflow steps completed",
    )
    for label, done in steps:
        st.write(("☑" if done else "○") + " " + label)
    st.caption(
        "Progress reflects available records and review decisions; it does not independently validate audit correctness."
    )


def render_case_dashboard():
    """Persistent case list and resume control."""
    st.markdown('<div id="case-dashboard"></div>', unsafe_allow_html=True)
    st.subheader("Audit case dashboard")
    conn = _workflow_db()
    pdfs = st.session_state.get("scan_pdfs") or {}
    if pdfs:
        case_id = _workflow_case_id()
        _ensure_workflow_case(
            conn,
            case_id,
            st.session_state.get("_heron_last_processed_name", "Loan document set"),
            _authenticated_identity()[0],
        )
        _persist_case_snapshot(conn, case_id)
    rows = conn.execute("""SELECT case_id,case_name,status,maker,checker,created_at,updated_at,
        critical_count,major_count,review_count,ocr_failure_count,documents_json,
        loan_reference,borrower_masked,assigned_to,due_date
        FROM audit_cases ORDER BY updated_at DESC""").fetchall()
    rows = [r for r in rows if can_view_case(conn, r[0])]
    visible_ids = {r[0] for r in rows}
    if not rows:
        st.info(
            "No audit cases have been saved yet. Upload and scan documents to create a case."
        )
        rows = []
    actor, can_make, can_check, role_claims = _authenticated_identity()
    with st.expander("Case assignment and due date", expanded=False):
        if rows:
            assignment_case = st.selectbox(
                "Case",
                [r[0] for r in rows],
                format_func=lambda cid: next(
                    (r[1] or cid for r in rows if r[0] == cid), cid
                ),
                key="heron_assignment_case",
            )
            assigned_to = st.text_input("Assigned auditor", key="heron_assignment_user")
            due_date = st.date_input("Audit due date", key="heron_assignment_due")
            if st.button(
                "Save assignment",
                key="heron_assignment_save",
                disabled=not can_make or not _case_editable(conn, assignment_case),
            ):
                from datetime import datetime

                conn.execute(
                    "UPDATE audit_cases SET assigned_to=?,due_date=?,updated_at=? WHERE case_id=?",
                    (
                        assigned_to.strip(),
                        due_date.isoformat(),
                        datetime.now(UTC).isoformat(timespec="seconds"),
                        assignment_case,
                    ),
                )
                _workflow_event(
                    conn,
                    assignment_case,
                    actor,
                    "Case assignment updated",
                    f"assigned_to={assigned_to}; due_date={due_date}",
                )
                conn.commit()
                st.success("Assignment and due date saved.")
                st.rerun()
    with st.expander("Admin settings", expanded=False):
        if "admin" not in role_claims.split():
            st.info(
                "Role assignment and trusted permissions are managed by the configured identity provider. This session does not have an admin claim."
            )
            st.caption(f"Current identity claims: {role_claims or 'none returned'}")
        else:
            existing_settings = dict(
                conn.execute(
                    "SELECT setting_key,setting_value FROM workspace_settings"
                ).fetchall()
            )
            current_ocr = existing_settings.get(
                "ocr_engine_mode", "Auto (PaddleOCR with fallback)"
            )
            ocr_mode = st.selectbox(
                "OCR engine preference",
                [
                    "Auto (PaddleOCR with fallback)",
                    "Tesseract fallback",
                    "PaddleOCR preferred",
                ],
                index=[
                    "Auto (PaddleOCR with fallback)",
                    "Tesseract fallback",
                    "PaddleOCR preferred",
                ].index(
                    current_ocr
                    if current_ocr
                    in [
                        "Auto (PaddleOCR with fallback)",
                        "Tesseract fallback",
                        "PaddleOCR preferred",
                    ]
                    else "Auto (PaddleOCR with fallback)"
                ),
                key="heron_admin_ocr_mode",
            )
            try:
                current_threshold = float(
                    existing_settings.get("low_confidence_threshold", "0.70")
                )
            except Exception:
                current_threshold = 0.70
            confidence_threshold = st.slider(
                "Low-confidence review threshold",
                0.0,
                1.0,
                value=max(0.0, min(1.0, current_threshold)),
                step=0.05,
                key="heron_admin_confidence_threshold",
            )
            st.caption(
                "Identity roles are administered in the identity provider, not overridden locally. Severity notes are policy guidance; they do not retroactively change finding classifications."
            )
            severity_rules = st.text_area(
                "Severity policy notes (one rule per line)",
                value=existing_settings.get(
                    "severity_rules",
                    "Critical: identity/signature/amount discrepancy\nMajor: material document mismatch\nMinor: non-material formatting issue",
                ),
                key="heron_admin_severity_rules",
            )
            report_template = st.selectbox(
                "Report template",
                [
                    "Standard loan audit",
                    "Detailed evidence report",
                    "Exception-only report",
                ],
                index=[
                    "Standard loan audit",
                    "Detailed evidence report",
                    "Exception-only report",
                ].index(
                    existing_settings.get("report_template", "Standard loan audit")
                    if existing_settings.get("report_template", "Standard loan audit")
                    in [
                        "Standard loan audit",
                        "Detailed evidence report",
                        "Exception-only report",
                    ]
                    else "Standard loan audit"
                ),
                key="heron_admin_report_template",
            )
            if st.button("Save admin settings", key="heron_admin_settings_save"):
                from datetime import datetime

                now = datetime.now(UTC).isoformat(timespec="seconds")
                values = {
                    "ocr_engine_mode": ocr_mode,
                    "low_confidence_threshold": str(confidence_threshold),
                    "severity_rules": severity_rules,
                    "report_template": report_template,
                }
                for setting_key, setting_value in values.items():
                    conn.execute(
                        "INSERT INTO workspace_settings(setting_key,setting_value,updated_by,updated_at) VALUES(?,?,?,?) ON CONFLICT(setting_key) DO UPDATE SET setting_value=excluded.setting_value,updated_by=excluded.updated_by,updated_at=excluded.updated_at",
                        (setting_key, setting_value, actor, now),
                    )
                conn.commit()
                st.success(
                    "Admin settings saved. OCR engine preference is recorded; engine-specific behavior depends on installed OCR support."
                )
    with st.expander("Document checklist configuration", expanded=False):
        default_checklist = [
            "Sanction letter",
            "Loan agreement",
            "KYC / Identity",
            "Bank statements",
            "Property documents",
        ]
        setting = conn.execute(
            "SELECT setting_value FROM workspace_settings WHERE setting_key='required_document_checklist'"
        ).fetchone()
        checklist_text = setting[0] if setting else "\n".join(default_checklist)
        checklist_text = st.text_area(
            "Required documents (one per line)",
            value=checklist_text,
            key="heron_required_docs_config",
        )
        current_scan = st.session_state.get("scan_report")
        if isinstance(current_scan, pd.DataFrame) and not current_scan.empty:
            present_text = current_scan.astype(str).agg(" ".join, axis=1).str.lower()
            checklist_items = [
                x.strip() for x in checklist_text.splitlines() if x.strip()
            ]
            if checklist_items:
                st.markdown("**Current document checklist**")
                for item in checklist_items:
                    present = bool(
                        present_text.str.contains(
                            re.escape(item.lower()), regex=True, na=False
                        ).any()
                    )
                    st.write(
                        ("☑ " if present else "○ ")
                        + item
                        + (
                            " — detected"
                            if present
                            else " — not detected in scan report"
                        )
                    )
        if st.button(
            "Save checklist configuration",
            key="heron_required_docs_save",
            disabled="admin" not in role_claims.split(),
        ):
            from datetime import datetime

            conn.execute(
                "INSERT INTO workspace_settings(setting_key,setting_value,updated_by,updated_at) VALUES(?,?,?,?) ON CONFLICT(setting_key) DO UPDATE SET setting_value=excluded.setting_value,updated_by=excluded.updated_by,updated_at=excluded.updated_at",
                (
                    "required_document_checklist",
                    checklist_text,
                    actor,
                    datetime.now(UTC).isoformat(timespec="seconds"),
                ),
            )
            conn.commit()
            st.success("Checklist saved.")
    if not rows:
        conn.close()
        return
    table_rows = []
    for row in rows:
        try:
            doc_count = len(json.loads(row[11] or "[]"))
        except Exception:
            doc_count = 0
        table_rows.append(
            {
                "Case / loan reference": row[12] or row[1] or row[0],
                "Borrower (masked)": row[13] or "—",
                "Documents": doc_count,
                "Status": row[2] or "Draft",
                "Critical": row[7] or 0,
                "Major": row[8] or 0,
                "Review pending": row[9] or 0,
                "OCR failures": row[10] or 0,
                "Maker": row[3] or "—",
                "Checker": row[4] or "—",
                "Assigned to": row[14] or "Unassigned",
                "Due date": row[15] or "—",
                "Last updated (UTC)": row[6] or "—",
                "Case ID": row[0],
                **dashboard_extras(conn, row[0]),
            }
        )
    case_df = pd.DataFrame(table_rows)
    st.markdown("#### Auditor workload")
    workload = (
        case_df.groupby("Assigned to", dropna=False)
        .agg(
            Cases=("Case ID", "count"),
            Critical=("Critical", "sum"),
            Major=("Major", "sum"),
            Pending=("Review pending", "sum"),
        )
        .reset_index()
    )
    st.dataframe(workload, use_container_width=True, hide_index=True)
    search = st.text_input(
        "Search cases",
        key="heron_case_search",
        placeholder="Case reference, status, maker…",
    )
    if search.strip():
        case_df = case_df[
            case_df.astype(str)
            .apply(lambda col: col.str.contains(search.strip(), case=False, na=False))
            .any(axis=1)
        ]
    f1, f2, f3, f4 = st.columns([1.3, 1.3, 1.2, 0.8])
    status_filter = f1.multiselect(
        "Filter by status",
        sorted({r["Status"] for r in table_rows}),
        key="v3_dash_status",
    )
    owner_filter = f2.multiselect(
        "Filter by reviewer",
        sorted({r["Assigned to"] for r in table_rows}),
        key="v3_dash_owner",
    )
    sort_by = f3.selectbox(
        "Sort by",
        [
            "Last updated (UTC)",
            "Due date",
            "Critical",
            "Open exceptions",
            "Review progress %",
            "Borrower (masked)",
        ],
        key="v3_dash_sort",
    )
    descending = f4.checkbox("Descending", value=True, key="v3_dash_desc")
    if status_filter:
        case_df = case_df[case_df["Status"].isin(status_filter)]
    if owner_filter:
        case_df = case_df[case_df["Assigned to"].isin(owner_filter)]
    case_df = case_df.sort_values(sort_by, ascending=not descending, kind="stable")
    order = [
        "Case / loan reference",
        "Borrower (masked)",
        "Loan amount (unverified)",
        "Status",
        "Maker",
        "Assigned to",
        "Due date",
        "Documents",
        "Fields reviewed",
        "Review progress %",
        "Findings",
        "Critical",
        "Open exceptions",
        "Resolved exceptions",
        "OCR failures",
        "Checker",
        "Last updated (UTC)",
    ]
    st.dataframe(case_df[order], use_container_width=True, hide_index=True)
    if case_df.empty:
        st.info("No cases match these filters.")
        conn.close()
        return
    with st.expander("Document version history", expanded=False):
        version_rows = conn.execute(
            "SELECT case_id,document_name,content_hash,uploaded_by,uploaded_at FROM case_document_versions ORDER BY version_id DESC LIMIT 200"
        ).fetchall()
        version_rows = [r for r in version_rows if r[0] in visible_ids]
        if version_rows:
            version_df = pd.DataFrame(
                version_rows,
                columns=[
                    "Case ID",
                    "Document",
                    "SHA-256",
                    "Uploaded by",
                    "Uploaded at (UTC)",
                ],
            )
            st.dataframe(version_df, use_container_width=True, hide_index=True)
        else:
            st.info("No document versions recorded yet.")
        st.markdown("**Replace a document with a new version**")
        if rows:
            version_case = st.selectbox(
                "Case for replacement",
                [r[0] for r in rows],
                key="heron_replace_version_case",
            )
            try:
                version_docs = json.loads(
                    conn.execute(
                        "SELECT documents_json FROM audit_cases WHERE case_id=?",
                        (version_case,),
                    ).fetchone()[0]
                    or "[]"
                )
            except Exception:
                version_docs = []
            if version_docs:
                version_doc_name = st.selectbox(
                    "Document to replace",
                    [d["name"] for d in version_docs],
                    key="heron_replace_version_doc",
                )
                new_version_file = st.file_uploader(
                    "Upload replacement PDF",
                    type=["pdf"],
                    key="heron_replace_version_upload",
                )
                if st.button(
                    "Save as new document version",
                    key="heron_replace_version_save",
                    disabled=new_version_file is None
                    or not can_make
                    or not _case_editable(conn, version_case),
                ):
                    from datetime import datetime

                    new_bytes = new_version_file.getvalue()
                    new_hash = hashlib.sha256(new_bytes).hexdigest()
                    case_dir = _data_dir() / "heronidp_case_files" / version_case
                    case_dir.mkdir(parents=True, exist_ok=True)
                    safe_name = re.sub(
                        r"[^A-Za-z0-9._-]+", "_", Path(version_doc_name).name
                    )[:160]
                    stored_name = new_hash[:12] + "_" + safe_name
                    stored_path = case_dir / stored_name
                    stored_path.write_bytes(_protect_upload(new_bytes))
                    version_docs = [
                        d for d in version_docs if d.get("name") != version_doc_name
                    ]
                    version_docs.append(
                        {
                            "name": version_doc_name,
                            "stored_name": stored_name,
                            "bytes": len(new_bytes),
                            "sha256": new_hash,
                        }
                    )
                    now = datetime.now(UTC).isoformat(timespec="seconds")
                    conn.execute(
                        "UPDATE audit_cases SET documents_json=?,snapshot_json='{}',updated_at=? WHERE case_id=?",
                        (
                            json.dumps(version_docs, ensure_ascii=False),
                            now,
                            version_case,
                        ),
                    )
                    conn.execute(
                        """
                        INSERT INTO case_document_versions
                        (case_id, document_name, content_hash, stored_path,
                         uploaded_by, uploaded_at)
                        VALUES (%s, %s, %s, %s, %s, %s)
                        ON CONFLICT (case_id, document_name, content_hash)
                        DO NOTHING
                        """,
                        (
                            version_case,
                            version_doc_name,
                            new_hash,
                            str(stored_path),
                            actor,
                            now,
                        ),
                    )
                    _workflow_event(
                        conn,
                        version_case,
                        actor,
                        "Document version replaced",
                        f"{version_doc_name}; SHA-256={new_hash}",
                    )
                    conn.commit()
                    if st.session_state.get("_heron_resumed_case_id") == version_case:
                        st.session_state.setdefault("scan_pdfs", {})[
                            version_doc_name
                        ] = new_bytes
                        st.session_state.pop("extraction_report", None)
                        st.session_state.pop("scan_report", None)
                        st.session_state.pop("audit_findings", None)
                    st.success(
                        "New document version saved. Earlier version files are retained in the case folder; rerun OCR and review affected fields."
                    )
                    st.rerun()
    chosen = st.selectbox(
        "Select case to open / resume",
        case_df["Case ID"].tolist(),
        format_func=lambda cid: next(
            (r["Case / loan reference"] for r in table_rows if r["Case ID"] == cid), cid
        ),
        key="heron_case_resume_select",
    )
    if st.button("Open / Resume audit", type="primary", key="heron_case_resume_button"):
        if _restore_case(conn, chosen):
            st.success(
                "Case restored. Saved reports and documents are loaded; rerun OCR if you need to refresh extraction."
            )
            st.rerun()
        else:
            st.error(
                "Could not restore this case. Check your access, the data key and the log file."
            )
    conn.close()


def _review_key(document, field_name, page, value):
    raw = "\x1f".join(map(str, [document, field_name, page, value]))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def render_interactive_pdf_viewer():
    """Single-page PDF viewer with navigation, zoom, rotation and source text highlighting."""
    pdf_files = st.session_state.get("scan_pdfs") or {}
    if not pdf_files:
        return
    st.markdown('<div id="interactive-viewer"></div>', unsafe_allow_html=True)
    st.subheader("Interactive document viewer")
    pending_jump = st.session_state.get("_heron_pending_source_jump")
    if pending_jump and pending_jump.get("document") in pdf_files:
        st.session_state["heron_interactive_pdf_doc"] = pending_jump["document"]
    document = st.selectbox(
        "Document to review", list(pdf_files), key="heron_interactive_pdf_doc"
    )
    import fitz

    try:
        with fitz.open(stream=pdf_files[document], filetype="pdf") as pdf:
            page_count = len(pdf)
    except Exception as exc:
        st.error(f"PDF viewer could not open this document: {exc}")
        return
    if page_count == 0:
        st.warning("The selected PDF has no pages.")
        return

    page_key = f"_heron_view_page_{document}"
    zoom_key = f"_heron_view_zoom_{document}"
    rotate_key = f"_heron_view_rotate_{document}"
    st.session_state.setdefault(page_key, 1)
    if pending_jump and pending_jump.get("document") == document:
        st.session_state[page_key] = max(
            1, min(page_count, int(pending_jump.get("page", 1)))
        )
        st.session_state.pop("_heron_pending_source_jump", None)
    st.session_state.setdefault(zoom_key, 1.35)
    st.session_state.setdefault(rotate_key, 0)

    nav1, nav2, nav3, nav4, nav5 = st.columns([1, 1.2, 1.2, 1.5, 1.5])
    with nav1:
        if st.button(
            "← Previous",
            key=f"heron_prev_{document}",
            disabled=st.session_state[page_key] <= 1,
        ):
            st.session_state[page_key] -= 1
    with nav2:
        if st.button(
            "Next →",
            key=f"heron_next_{document}",
            disabled=st.session_state[page_key] >= page_count,
        ):
            st.session_state[page_key] += 1
    with nav3:
        st.number_input(
            "Jump to page",
            min_value=1,
            max_value=page_count,
            step=1,
            key=f"heron_jump_input_{document}",
        )
        if st.button("Go", key=f"heron_jump_go_{document}"):
            st.session_state[page_key] = int(
                st.session_state[f"heron_jump_input_{document}"]
            )
    with nav4:
        st.slider("Zoom", min_value=0.5, max_value=3.0, step=0.1, key=zoom_key)
    with nav5:
        rotate_options = [0, 90, 180, 270]
        st.selectbox(
            "Rotate", rotate_options, key=rotate_key, format_func=lambda x: f"{x}°"
        )
    fit_width = st.checkbox(
        "Fit page to viewer width", value=True, key=f"heron_fit_width_{document}"
    )

    extraction = st.session_state.get("extraction_report")
    if extraction is None:
        extraction = pd.DataFrame(columns=["Document", "Field", "Value", "Page"])
    doc_rows = extraction[
        extraction.get("Document", pd.Series(dtype=str)).astype(str) == str(document)
    ].copy()
    field_options = []
    for _, row in doc_rows.iterrows():
        field_options.append(
            f"{row.get('Field', 'Field')} · {row.get('Value', '')} · page {row.get('Page', '?')}"
        )
    selected_field = st.selectbox(
        "Extracted field — select to jump to source",
        ["(none)"] + field_options,
        key=f"heron_field_jump_{document}",
    )
    highlight_value = ""
    target_page = st.session_state[page_key]
    if selected_field != "(none)":
        idx = field_options.index(selected_field)
        selected_row = doc_rows.iloc[idx]
        highlight_value = str(selected_row.get("Value", "")).strip()
        try:
            target_page = int(selected_row.get("Page", target_page))
        except (TypeError, ValueError):
            target_page = st.session_state[page_key]
        if st.button("Jump to selected field", key=f"heron_jump_field_{document}"):
            st.session_state[page_key] = max(1, min(page_count, target_page))
            st.rerun()

    page_number = max(1, min(page_count, int(st.session_state[page_key])))
    st.session_state[page_key] = page_number
    try:
        with fitz.open(stream=pdf_files[document], filetype="pdf") as pdf:
            page = pdf[page_number - 1]
            if highlight_value and highlight_value.lower() not in {
                "",
                "nan",
                "none",
                "not found",
            }:
                # Search exact extracted text and mark source rectangles where available.
                rects = page.search_for(highlight_value[:160], quads=False)
                if not rects:
                    # Try a shorter distinctive phrase from the extracted value.
                    terms = [
                        t for t in re.split(r"\s+", highlight_value) if len(t) >= 4
                    ]
                    for term in terms[:4]:
                        rects = page.search_for(term[:60], quads=False)
                        if rects:
                            break
                for rect in rects:
                    page.draw_rect(
                        rect, color=(0.95, 0.55, 0.05), width=2.2, overlay=True
                    )
                    page.draw_rect(
                        rect,
                        color=(1.0, 0.82, 0.2),
                        fill=(1.0, 0.82, 0.2),
                        fill_opacity=0.18,
                        overlay=True,
                    )
                if rects:
                    st.success(f"Source text highlighted on page {page_number}.")
                else:
                    st.info(
                        "Selected value was not found as searchable PDF text. It may be image-based OCR; inspect the page manually."
                    )
            page.set_rotation(int(st.session_state[rotate_key]))
            pix = page.get_pixmap(
                matrix=fitz.Matrix(
                    float(st.session_state[zoom_key]), float(st.session_state[zoom_key])
                ),
                alpha=False,
            )
            image_bytes = pix.tobytes("png")
        st.caption(
            f"Page {page_number} of {page_count} · {st.session_state[zoom_key]:.1f}× · rotation {st.session_state[rotate_key]}°"
        )
        if fit_width:
            st.image(
                image_bytes,
                use_container_width=True,
                caption=f"{Path(document).name} — page {page_number}",
            )
        else:
            # Display at rendered pixel width so zooming in can reveal page detail.
            st.image(
                image_bytes,
                width=min(int(pix.width), 1800),
                caption=f"{Path(document).name} — page {page_number}",
            )
    except Exception as exc:
        st.error(f"Could not render page: {exc}")


def _log_correction(
    conn, case_id, review_key, doc, field, page, extracted, new_value, reason, actor
):
    """Append previous value, revised value, reason and actor when a correction changes.

    Raises ValueError (nothing written) when a change has no reason."""
    row = conn.execute(
        "SELECT corrected_value FROM field_reviews WHERE case_id=? AND review_key=?",
        (case_id, review_key),
    ).fetchone()
    previous = (row[0] if row and row[0] else "") or ""
    if new_value is None or (not isinstance(new_value, str) and pd.isna(new_value)):
        new_value = ""
    new_value = str(new_value).strip()
    if new_value == previous.strip():
        return False
    hh.record_correction(
        conn,
        case_id,
        review_key,
        doc,
        field,
        page,
        previous or extracted,
        new_value,
        reason,
        actor,
    )
    return True


def render_field_review_and_workflow(slots):
    """Session-visible review controls backed by the PostgreSQL workflow database."""
    extraction = st.session_state.get("extraction_report")
    scan_pdfs = st.session_state.get("scan_pdfs") or {}
    if (
        extraction is None
        or extraction.empty
        or not {"Document", "Field", "Value"}.issubset(extraction.columns)
    ):
        st.info("Scan and extract documents before starting field verification.")
        return
    st.subheader("Field verification & exception management")
    st.caption(
        "Corrections and decisions are stored separately from OCR output. Source values remain unchanged."
    )
    case_id = _workflow_case_id()
    actor, can_make, can_check, role_claims = _authenticated_identity()
    st.caption(
        f"Signed in as: **{actor}** · Role claims: {role_claims or 'not supplied by identity provider'}"
    )
    if DEV_MODE:
        st.warning(
            "Development mode: checker approval is disabled because this session has no trusted role identity."
        )
    elif not role_claims:
        st.warning(
            "No trusted maker/checker role claim was returned. Workflow actions are restricted until roles are configured in the identity provider."
        )
    try:
        conn = _workflow_db()
    except Exception as exc:
        st.error(f"Persistent workflow store is unavailable: {exc}")
        st.warning(
            "Review controls cannot be saved until the app directory is writable."
        )
        return
    case_name = st.session_state.get("_heron_last_processed_name", "Loan document set")
    _ensure_workflow_case(conn, case_id, case_name, actor)
    case = conn.execute(
        "SELECT status,maker,checker,decision_note FROM audit_cases WHERE case_id=?",
        (case_id,),
    ).fetchone()
    status, maker, checker, decision_note = case
    locked = not can_make or status not in EDITABLE_STATUSES
    if status not in EDITABLE_STATUSES:
        st.info(f"Case is {status}. Field reviews are locked.")
    status_display = {"Submitted for Checker": "Under Review"}.get(status, status)
    st.caption(
        f"Case status: **{status_display}** · Maker: {maker or '—'} · Checker: {checker or '—'}"
    )
    with slots["approval"]:
        render_audit_progress(case_id, conn)

    # Build a stable editable review list, including extracted values and action columns.
    records = []
    for _, row in extraction.iterrows():
        document = str(row.get("Document", ""))
        field_name = str(row.get("Field", ""))
        value = str(row.get("Value", ""))
        page = str(row.get("Page", ""))
        key = _review_key(document, field_name, page, value)
        saved = conn.execute(
            "SELECT corrected_value,decision,severity,comment,waiver_justification FROM field_reviews WHERE case_id=? AND review_key=?",
            (case_id, key),
        ).fetchone()
        records.append(
            {
                "Document": document,
                "Field": field_name,
                "Page": page,
                "Extracted value": value,
                "Value status": field_state(
                    value, saved[0] if saved else "", saved[1] if saved else "Pending"
                ),
                "OCR confidence": row.get("Confidence", row.get("OCR confidence", "")),
                "Source review": str(row.get("Review", "")),
                "Corrected / override value": saved[0] if saved else "",
                "Decision": saved[1] if saved else "Pending",
                "Severity": saved[2] if saved else "Minor",
                "Auditor comment": saved[3] if saved else "",
                "Waiver justification": saved[4] if saved else "",
                "_review_key": key,
            }
        )
    review_df = pd.DataFrame(records)
    st.markdown("#### Review queue")
    if not review_df.empty:
        needs_review_mask = review_df["Source review"].astype(str).str.contains(
            "VERIFY|MISSING|NOT DETECTED|NOT EVALUATED|CONFLICT|FAILED|MANUAL REVIEW",
            case=False,
            na=False,
        ) | review_df["Decision"].astype(str).str.lower().isin(
            ["pending", "discrepancy"]
        )
        try:
            settings_conn = _workflow_db()
            threshold_row = settings_conn.execute(
                "SELECT setting_value FROM workspace_settings WHERE setting_key='low_confidence_threshold'"
            ).fetchone()
            settings_conn.close()
            low_confidence_threshold = (
                float(threshold_row[0]) if threshold_row else 0.70
            )
            confidence_numeric = pd.to_numeric(
                review_df["OCR confidence"], errors="coerce"
            )
            needs_review_mask = needs_review_mask | (
                confidence_numeric.notna()
                & (confidence_numeric < low_confidence_threshold)
            )
        except Exception:
            low_confidence_threshold = 0.70
        queue_df = review_df[needs_review_mask].copy()
        q1, q2 = st.columns([2, 1])
        with q1:
            queue_search = st.text_input(
                "Search review queue",
                key=f"heron_queue_search_{case_id}",
                placeholder="Document, field, extracted value…",
            )
        with q2:
            queue_filter = st.selectbox(
                "Queue view",
                ["Needs review", "All fields"],
                key=f"heron_queue_filter_{case_id}",
            )
        if queue_filter == "All fields":
            queue_df = review_df.copy()
        if queue_search.strip():
            queue_df = queue_df[
                queue_df.astype(str)
                .apply(
                    lambda col: col.str.contains(
                        queue_search.strip(), case=False, na=False
                    )
                )
                .any(axis=1)
            ]
        try:
            assignment_rows = conn.execute(
                "SELECT review_key,assigned_to FROM field_assignments WHERE case_id=?",
                (case_id,),
            ).fetchall()
            assignment_map = dict(assignment_rows)
            queue_df["Assigned to"] = (
                queue_df["_review_key"].map(assignment_map).fillna("")
            )
        except Exception:
            queue_df["Assigned to"] = ""
        st.dataframe(
            queue_df[
                [
                    "Document",
                    "Field",
                    "Page",
                    "Extracted value",
                    "OCR confidence",
                    "Decision",
                    "Assigned to",
                    "Source review",
                ]
            ],
            use_container_width=True,
            hide_index=True,
        )
        if not queue_df.empty:
            source_options = queue_df.index.tolist()
            source_idx = st.selectbox(
                "Review source item",
                source_options,
                format_func=lambda idx: (
                    f"{queue_df.loc[idx, 'Document']} · {queue_df.loc[idx, 'Field']} · page {queue_df.loc[idx, 'Page']}"
                ),
                key=f"heron_queue_source_{case_id}",
            )
            if st.button("Review source page", key=f"heron_queue_jump_{case_id}"):
                docname = str(queue_df.loc[source_idx, "Document"])
                try:
                    page_num = max(1, int(float(queue_df.loc[source_idx, "Page"])))
                except Exception:
                    page_num = 1
                st.session_state["_heron_pending_source_jump"] = {
                    "document": docname,
                    "page": page_num,
                }
                st.toast("Page opened in the document viewer at the top of this tab.")
                st.rerun()

        st.markdown("#### Split-screen source review")
        split_options = review_df.index.tolist()
        split_idx = st.selectbox(
            "Field to inspect",
            split_options,
            format_func=lambda idx: (
                f"{review_df.loc[idx, 'Document']} · {review_df.loc[idx, 'Field']} · page {review_df.loc[idx, 'Page']}"
            ),
            key=f"heron_split_review_field_{case_id}",
        )
        selected_review = review_df.loc[split_idx]
        left_source, right_review = st.columns([1.25, 1])
        with left_source:
            st.markdown("**Source PDF page**")
            source_bytes = scan_pdfs.get(str(selected_review["Document"]))
            try:
                import fitz

                with fitz.open(stream=source_bytes, filetype="pdf") as source_pdf:
                    page_number = max(
                        1, min(len(source_pdf), int(float(selected_review["Page"])))
                    )
                    source_page = source_pdf[page_number - 1]
                    source_text = str(selected_review["Extracted value"])
                    if source_text and source_text.lower() not in {
                        "nan",
                        "none",
                        "not found",
                    }:
                        rects = source_page.search_for(source_text[:120])
                        for rect in rects:
                            source_page.draw_rect(
                                rect, color=(1, 0.55, 0), width=2, overlay=True
                            )
                    source_pix = source_page.get_pixmap(
                        matrix=fitz.Matrix(1.1, 1.1), alpha=False
                    )
                    st.image(source_pix.tobytes("png"), use_container_width=True)
                    st.caption(f"{selected_review['Document']} · page {page_number}")
            except Exception as source_exc:
                st.warning(f"Source page could not be rendered: {source_exc}")
        with right_review:
            st.markdown("**Extracted field**")
            st.write(f"Field: {selected_review['Field']}")
            st.write(f"OCR value: {selected_review['Extracted value']}")
            st.write(
                f"Confidence: {selected_review['OCR confidence'] or 'Not provided'}"
            )
            st.write(
                f"Review status: {selected_review['Source review'] or 'Not provided'}"
            )
            split_corrected = st.text_input(
                "Corrected value",
                value=str(selected_review["Corrected / override value"] or ""),
                key=f"heron_split_corrected_{case_id}_{split_idx}",
            )
            split_decision = st.selectbox(
                "Auditor decision",
                ["Pending", "Verified", "Discrepancy", "Waived", "Not applicable"],
                index=[
                    "Pending",
                    "Verified",
                    "Discrepancy",
                    "Waived",
                    "Not applicable",
                ].index(
                    str(selected_review["Decision"])
                    if str(selected_review["Decision"])
                    in [
                        "Pending",
                        "Verified",
                        "Discrepancy",
                        "Waived",
                        "Not applicable",
                    ]
                    else "Pending"
                ),
                key=f"heron_split_decision_{case_id}_{split_idx}",
            )
            split_comment = st.text_area(
                "Review comment / waiver justification",
                value=str(selected_review["Auditor comment"] or ""),
                key=f"heron_split_comment_{case_id}_{split_idx}",
            )
            if st.button(
                "Save split-screen review",
                key=f"heron_split_save_{case_id}_{split_idx}",
                disabled=locked,
            ):
                if (
                    split_decision in {"Waived", "Not applicable"}
                    and not split_comment.strip()
                ):
                    st.error(
                        "Waived and Not applicable decisions need a justification."
                    )
                else:
                    from datetime import datetime

                    now = datetime.now(UTC).isoformat(timespec="seconds")
                    try:
                        _log_correction(
                            conn,
                            case_id,
                            records[split_idx]["_review_key"],
                            selected_review["Document"],
                            selected_review["Field"],
                            selected_review["Page"],
                            selected_review["Extracted value"],
                            split_corrected,
                            split_comment,
                            actor,
                        )
                    except ValueError as exc:
                        st.error(f"Correction not saved: {exc}")
                        conn.rollback()
                        st.stop()
                    conn.execute(
                        """INSERT INTO field_reviews
                        (case_id,review_key,document,field_name,page,extracted_value,corrected_value,decision,severity,comment,waiver_justification,updated_by,updated_at)
                        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
                        ON CONFLICT(case_id,review_key) DO UPDATE SET corrected_value=excluded.corrected_value,
                        decision=excluded.decision,comment=excluded.comment,waiver_justification=excluded.waiver_justification,
                        updated_by=excluded.updated_by,updated_at=excluded.updated_at""",
                        (
                            case_id,
                            records[split_idx]["_review_key"],
                            selected_review["Document"],
                            selected_review["Field"],
                            selected_review["Page"],
                            selected_review["Extracted value"],
                            split_corrected,
                            split_decision,
                            str(selected_review["Severity"]),
                            split_comment,
                            split_comment if split_decision == "Waived" else "",
                            actor,
                            now,
                        ),
                    )
                    _workflow_event(
                        conn,
                        case_id,
                        actor,
                        "Split-screen field review saved",
                        f"{selected_review['Document']} | {selected_review['Field']} | {split_decision}",
                    )
                    conn.commit()
                    st.success("Field review saved.")
                    st.rerun()

        st.markdown("#### Bulk review")
        bulk_df = queue_df[["Document", "Field", "Page", "Extracted value"]].copy()
        bulk_df.insert(0, "Select", False)
        selected_bulk = st.data_editor(
            bulk_df,
            key=f"heron_bulk_review_{case_id}",
            use_container_width=True,
            hide_index=True,
            column_config={"Select": st.column_config.CheckboxColumn(default=False)},
        )
        if st.button(
            "Mark selected fields verified",
            key=f"heron_bulk_verify_{case_id}",
            disabled=locked or not bool(selected_bulk["Select"].any()),
        ):
            from datetime import datetime

            now = datetime.now(UTC).isoformat(timespec="seconds")
            selected_indices = selected_bulk.index[selected_bulk["Select"]].tolist()
            for idx in selected_indices:
                rec = records[idx]
                conn.execute(
                    """INSERT INTO field_reviews
                    (case_id,review_key,document,field_name,page,extracted_value,corrected_value,decision,severity,comment,waiver_justification,updated_by,updated_at)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(case_id,review_key) DO UPDATE SET decision='Verified',updated_by=excluded.updated_by,updated_at=excluded.updated_at""",
                    (
                        case_id,
                        rec["_review_key"],
                        rec["Document"],
                        rec["Field"],
                        rec["Page"],
                        rec["Extracted value"],
                        "",
                        "Verified",
                        "Minor",
                        "Bulk marked verified by auditor",
                        "",
                        actor,
                        now,
                    ),
                )
                _workflow_event(
                    conn,
                    case_id,
                    actor,
                    "Field verified",
                    f"{rec['Document']} | {rec['Field']} | page {rec['Page']}",
                )
            conn.commit()
            st.success(
                f"Marked {len(selected_indices)} field(s) verified. Verify source evidence before using this action."
            )
            st.rerun()
        action_cols = st.columns([1, 1, 1])
        severity_choice = st.selectbox(
            "Set selected severity",
            ["Critical", "Major", "Minor", "Info"],
            key=f"heron_bulk_severity_{case_id}",
        )
        if action_cols[0].button(
            "Apply severity",
            key=f"heron_bulk_apply_severity_{case_id}",
            disabled=locked or not bool(selected_bulk["Select"].any()),
        ):
            from datetime import datetime

            now = datetime.now(UTC).isoformat(timespec="seconds")
            for idx in selected_bulk.index[selected_bulk["Select"]].tolist():
                rec = records[idx]
                conn.execute(
                    """INSERT INTO field_reviews
                    (case_id,review_key,document,field_name,page,extracted_value,corrected_value,decision,severity,comment,waiver_justification,updated_by,updated_at)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(case_id,review_key) DO UPDATE SET severity=excluded.severity,updated_by=excluded.updated_by,updated_at=excluded.updated_at""",
                    (
                        case_id,
                        rec["_review_key"],
                        rec["Document"],
                        rec["Field"],
                        rec["Page"],
                        rec["Extracted value"],
                        "",
                        "Pending",
                        severity_choice,
                        "",
                        "",
                        actor,
                        now,
                    ),
                )
            conn.commit()
            st.success("Severity updated for selected fields.")
            st.rerun()
        assignee = st.text_input(
            "Assign selected to auditor", key=f"heron_bulk_assignee_{case_id}"
        )
        if action_cols[1].button(
            "Assign selected",
            key=f"heron_bulk_assign_{case_id}",
            disabled=locked
            or not bool(selected_bulk["Select"].any())
            or not assignee.strip(),
        ):
            from datetime import datetime

            now = datetime.now(UTC).isoformat(timespec="seconds")
            for idx in selected_bulk.index[selected_bulk["Select"]].tolist():
                rec = records[idx]
                conn.execute(
                    "INSERT INTO field_assignments VALUES(?,?,?,?,?) ON CONFLICT(case_id,review_key) DO UPDATE SET assigned_to=excluded.assigned_to,assigned_by=excluded.assigned_by,updated_at=excluded.updated_at",
                    (case_id, rec["_review_key"], assignee.strip(), actor, now),
                )
                _workflow_event(
                    conn,
                    case_id,
                    actor,
                    "Field assigned",
                    f"{rec['Document']} | {rec['Field']} | assigned_to={assignee.strip()}",
                )
            conn.commit()
            st.success("Selected fields assigned.")
            st.rerun()
        selected_export = selected_bulk[selected_bulk["Select"]].drop(
            columns=["Select"]
        )
        action_cols[2].download_button(
            "Export selected",
            hh.sanitize_frame(selected_export).to_csv(index=False).encode("utf-8"),
            f"selected_review_items_{case_id}.csv",
            "text/csv",
            disabled=selected_export.empty,
            key=f"heron_bulk_export_{case_id}",
        )

    st.markdown("#### Review extracted fields")
    edited = st.data_editor(
        review_df.drop(columns=["_review_key", "OCR confidence", "Source review"]),
        key=f"heron_field_review_editor_{case_id}",
        use_container_width=True,
        hide_index=True,
        disabled=["Document", "Field", "Page", "Extracted value", "Value status"],
        column_config={
            "Decision": st.column_config.SelectboxColumn(
                options=[
                    "Pending",
                    "Verified",
                    "Discrepancy",
                    "Waived",
                    "Not applicable",
                ],
                required=True,
            ),
            "Severity": st.column_config.SelectboxColumn(
                options=["Critical", "Major", "Minor", "Info"], required=True
            ),
            "Corrected / override value": st.column_config.TextColumn(),
            "Auditor comment": st.column_config.TextColumn(),
            "Waiver justification": st.column_config.TextColumn(),
        },
    )
    if st.button(
        "Save field reviews & exceptions",
        type="primary",
        key=f"heron_save_reviews_{case_id}",
        disabled=locked,
    ):
        from datetime import datetime

        now = datetime.now(UTC).isoformat(timespec="seconds")
        for row_index, (_, row) in enumerate(edited.iterrows()):
            old = records[row_index]
            decision = str(row.get("Decision", "Pending"))
            severity = str(row.get("Severity", "Minor"))
            waiver = str(row.get("Waiver justification", "")).strip()
            if (
                decision == "Not applicable"
                and not str(row.get("Auditor comment", "")).strip()
            ):
                st.error(
                    f"Not applicable needs an auditor comment: {old['Document']} — {old['Field']}"
                )
                conn.close()
                return
            if decision == "Waived" and not waiver:
                st.error(
                    f"Waiver requires a justification: {old['Document']} — {old['Field']}"
                )
                conn.close()
                return
            if all(
                str(row.get(c, "")) == str(old.get(c, ""))
                for c in (
                    "Corrected / override value",
                    "Decision",
                    "Severity",
                    "Auditor comment",
                    "Waiver justification",
                )
            ):
                continue
            try:
                _log_correction(
                    conn,
                    case_id,
                    old["_review_key"],
                    old["Document"],
                    old["Field"],
                    old["Page"],
                    old["Extracted value"],
                    row.get("Corrected / override value", ""),
                    str(row.get("Auditor comment", "")),
                    actor,
                )
            except ValueError as exc:
                conn.rollback()
                st.error(
                    f"Correction needs a reason in 'Auditor comment': "
                    f"{old['Document']} — {old['Field']} ({exc})"
                )
                conn.close()
                return
            values = (
                str(row.get("Corrected / override value", "")),
                decision,
                severity,
                str(row.get("Auditor comment", "")),
                waiver,
                actor,
                now,
            )
            conn.execute(
                """INSERT INTO field_reviews
                (case_id,review_key,document,field_name,page,extracted_value,corrected_value,decision,severity,comment,waiver_justification,updated_by,updated_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(case_id,review_key) DO UPDATE SET corrected_value=excluded.corrected_value,
                decision=excluded.decision,severity=excluded.severity,comment=excluded.comment,
                waiver_justification=excluded.waiver_justification,updated_by=excluded.updated_by,updated_at=excluded.updated_at""",
                (
                    case_id,
                    old["_review_key"],
                    old["Document"],
                    old["Field"],
                    old["Page"],
                    old["Extracted value"],
                    *values,
                ),
            )
            _workflow_event(
                conn,
                case_id,
                actor,
                "Field review saved",
                f"{old['Document']} | {old['Field']} | decision={decision} | severity={severity}",
            )
        conn.execute(
            "UPDATE audit_cases SET updated_at=? WHERE case_id=?", (now, case_id)
        )
        _workflow_event(
            conn, case_id, actor, "Field reviews saved", f"{len(edited)} field row(s)"
        )
        conn.commit()
        st.success(
            "Field decisions, corrections, comments and exceptions saved to the workflow database."
        )
        st.rerun()

    with slots["findings"]:
        st.markdown("#### Cross-document rule verification")
        findings = st.session_state.get("audit_findings")
        if findings is not None and not findings.empty:
            rule_editor = findings.copy()
            if "Auditor decision" not in rule_editor:
                rule_editor["Auditor decision"] = "Pending"
            if "Auditor comment" not in rule_editor:
                rule_editor["Auditor comment"] = ""
            try:
                conn.execute(
                    "CREATE TABLE IF NOT EXISTS rule_reviews(case_id TEXT, rule_key TEXT, decision TEXT, comment TEXT, actor TEXT, updated_at TEXT, PRIMARY KEY(case_id,rule_key))"
                )
                saved_rules = {
                    r[0]: (r[1], r[2])
                    for r in conn.execute(
                        "SELECT rule_key,decision,comment FROM rule_reviews WHERE case_id=?",
                        (case_id,),
                    ).fetchall()
                }
                for idx, rule_row in rule_editor.iterrows():
                    rule_key = str(rule_row.get("Rule", f"rule-{idx}"))
                    if rule_key in saved_rules:
                        rule_editor.at[idx, "Auditor decision"] = saved_rules[rule_key][
                            0
                        ]
                        rule_editor.at[idx, "Auditor comment"] = saved_rules[rule_key][
                            1
                        ]
            except Exception:
                pass
            rule_editor = st.data_editor(
                rule_editor,
                key=f"heron_rule_review_{case_id}",
                use_container_width=True,
                hide_index=True,
            )
            if st.button(
                "Save cross-document rule decisions",
                key=f"heron_save_rule_review_{case_id}",
                disabled=(not can_make and not can_check)
                if status in EDITABLE_STATUSES
                else (status == "Approved" or not can_check),
            ):
                conn.execute(
                    "CREATE TABLE IF NOT EXISTS rule_reviews(case_id TEXT, rule_key TEXT, decision TEXT, comment TEXT, actor TEXT, updated_at TEXT, PRIMARY KEY(case_id,rule_key))"
                )
                from datetime import datetime

                now = datetime.now(UTC).isoformat(timespec="seconds")
                for i, row in rule_editor.iterrows():
                    rule = str(row.get("Rule", f"rule-{i}"))
                    decision = str(row.get("Auditor decision", "Pending"))
                    comment = str(row.get("Auditor comment", "")).strip()
                    if decision.lower() == "waived" and not comment:
                        st.error(f"Waiver justification is required for rule: {rule}")
                        conn.close()
                        return
                    conn.execute(
                        "INSERT INTO rule_reviews VALUES(?,?,?,?,?,?) ON CONFLICT(case_id,rule_key) DO UPDATE SET decision=excluded.decision,comment=excluded.comment,actor=excluded.actor,updated_at=excluded.updated_at",
                        (case_id, rule, decision, comment, actor, now),
                    )
                    _workflow_event(
                        conn,
                        case_id,
                        actor,
                        "Cross-document rule reviewed",
                        f"{rule}: {decision}; {comment}",
                    )
                conn.commit()
                st.success("Rule decisions saved.")
                st.rerun()
        else:
            st.info(
                "Run cross-document checks to create rules for auditor verification."
            )

    with slots["approval"]:
        st.markdown("#### Audit workflow / sign-off")
        st.write(
            f"**Case status:** {status} · **Maker:** {maker or '—'} · **Checker:** {checker or '—'}"
        )
        st.caption(
            "Approval needs a checker other than the maker, a submitted case, completed cross-document checks and no open critical items."
        )
        workflow_note = st.text_area(
            "Workflow decision note / send-back reason",
            value=decision_note or "",
            key=f"heron_workflow_note_{case_id}",
        )
        wc1, wc2, wc3, wc4 = st.columns(4)
        if wc1.button(
            "Save Draft / Progress", key=f"heron_save_draft_{case_id}", disabled=locked
        ):
            from datetime import datetime

            now = datetime.now(UTC).isoformat(timespec="seconds")
            conn.execute(
                "UPDATE audit_cases SET updated_at=?,decision_note=? WHERE case_id=?",
                (now, workflow_note, case_id),
            )
            _workflow_event(conn, case_id, actor, "Draft saved", workflow_note)
            _persist_case_snapshot(conn, case_id)
            conn.commit()
            st.success("Draft and current document/report snapshot saved.")
            st.rerun()
        if wc2.button(
            "Submit for Checker",
            key=f"heron_submit_checker_{case_id}",
            disabled=not can_make
            or actor == checker
            or status not in {"Draft", "Sent Back"},
        ):
            from datetime import datetime

            now = datetime.now(UTC).isoformat(timespec="seconds")
            try:
                hh.validate_transition(status, "Under Review", actor, maker, False)
            except (PermissionError, ValueError) as exc:
                st.error(f"Not allowed: {exc}")
                st.stop()
            _persist_case_snapshot(conn, case_id)
            conn.execute(
                "UPDATE audit_cases SET status='Under Review',updated_at=?,decision_note=? WHERE case_id=?",
                (now, workflow_note, case_id),
            )
            _workflow_event(
                conn, case_id, actor, "Submitted for Checker", workflow_note
            )
            conn.commit()
            st.success("Submitted for independent checker review.")
            st.rerun()

        findings_now = st.session_state.get("audit_findings")
        unresolved_critical = unresolved_critical_findings(conn, case_id, findings_now)
        same_person = actor.casefold() == str(maker or "").casefold()
        checker_allowed = bool(
            can_check
            and not same_person
            and status in {"Under Review", "Submitted for Checker"}
        )
        st.caption(f"Unresolved critical findings: **{unresolved_critical}**")
        approve_confirm = st.checkbox(
            "I confirm I reviewed the source evidence and approval is appropriate",
            key=f"heron_approve_confirm_{case_id}",
        )
        cross_checks_done = isinstance(findings_now, pd.DataFrame)
        critical_fields, critical_exceptions, critical_manual = approval_blockers(
            conn, case_id
        )
        st.caption(
            f"Open critical field reviews: **{critical_fields}** · Open critical exceptions: **{critical_exceptions}** · Open critical auditor findings: **{critical_manual}**"
        )
        approve_disabled = (
            not checker_allowed
            or unresolved_critical > 0
            or critical_fields > 0
            or critical_exceptions > 0
            or critical_manual > 0
            or not approve_confirm
            or not cross_checks_done
        )
        if not cross_checks_done:
            st.warning("Run cross-document checks before checker approval.")
        if wc3.button(
            "Approve / Sign Off",
            key=f"heron_approve_audit_{case_id}",
            disabled=approve_disabled,
        ):
            try:
                approve_case(conn, case_id, actor, workflow_note)
            except Exception as exc:
                logger.exception("Approval failed")
                st.error(f"Approval was not completed: {exc}")
            else:
                st.rerun()
        sendback_confirm = st.checkbox(
            "I confirm sending this audit back to the maker",
            key=f"heron_sendback_confirm_{case_id}",
        )
        if wc4.button(
            "Reject / Send Back",
            key=f"heron_send_back_{case_id}",
            disabled=not can_check
            or same_person
            or status not in {"Under Review", "Submitted for Checker"}
            or not sendback_confirm,
        ):
            from datetime import datetime

            now = datetime.now(UTC).isoformat(timespec="seconds")
            if not workflow_note.strip():
                st.error(
                    "Enter a send-back reason in the workflow decision note before sending back."
                )
            else:
                try:
                    hh.validate_transition(
                        status, "Sent Back", actor, maker, can_check, workflow_note
                    )
                except (PermissionError, ValueError) as exc:
                    st.error(f"Not allowed: {exc}")
                    st.stop()
                conn.execute(
                    "UPDATE audit_cases SET status='Sent Back',checker=?,updated_at=?,decision_note=? WHERE case_id=?",
                    (actor, now, workflow_note, case_id),
                )
                _workflow_event(conn, case_id, actor, "Audit sent back", workflow_note)
                conn.commit()
                st.success("Audit sent back.")
                st.rerun()

        if status == "Approved":
            reopen_reason = st.text_input(
                "Reason for reopening", key=f"v2_reopen_reason_{case_id}"
            )
            if st.button(
                "Reopen approved case",
                key=f"v2_reopen_{case_id}",
                disabled=not can_check or not reopen_reason.strip(),
            ):
                try:
                    hh.validate_transition(
                        status, "Sent Back", actor, "", can_check, reopen_reason
                    )
                except (PermissionError, ValueError) as exc:
                    st.error(f"Not allowed: {exc}")
                    st.stop()
                conn.execute(
                    "UPDATE audit_cases SET status='Sent Back',updated_at=? WHERE case_id=?",
                    (_utc_now(), case_id),
                )
                _workflow_event(
                    conn,
                    case_id,
                    actor,
                    "Approved case reopened",
                    f"previous checker={checker}; reason={reopen_reason}",
                )
                conn.commit()
                st.rerun()

        st.markdown("#### Audit trail")
        events = pd.read_sql_query(
            """
            SELECT
                created_at AS "Time (UTC)",
                actor_id AS "User",
                action AS "Action",
                COALESCE(details->>'description', details::text) AS "Details"
            FROM audit_events
            WHERE resource_type = 'loan_case'
            AND resource_id = %s
            ORDER BY created_at DESC, event_id DESC
            """,
            conn,
            params=(case_id,),
        )
        if events.empty:
            st.info("No workflow events recorded yet.")
        else:
            st.dataframe(events, use_container_width=True, hide_index=True)
            st.download_button(
                "Download audit trail CSV",
                hh.sanitize_frame(events).to_csv(index=False).encode("utf-8"),
                f"audit_trail_{case_id}.csv",
                "text/csv",
                key=f"heron_trail_csv_{case_id}",
            )
    conn.close()


def render_page_viewer():
    """Show every page of a scanned PDF, highlighting pages that need review."""
    pdf_files = st.session_state.get("scan_pdfs")
    if not pdf_files:
        return
    st.subheader("Document pages")
    name = st.selectbox("Document", list(pdf_files), key="page_viewer_document")

    # Only the selected document is rendered, and only once per scan.
    cached = st.session_state.get("page_images")
    if not cached or cached[0] != name:
        try:
            cached = (name, render_page_images(pdf_files[name]))
        except Exception as exc:
            st.error(f"Could not display pages: {exc}")
            return
        st.session_state["page_images"] = cached
    images = cached[1]

    extraction = st.session_state.get("extraction_report")
    if extraction is None:
        extraction = pd.DataFrame(
            columns=["Document", "Field", "Value", "Page", "Review"]
        )
    rows = extraction[extraction["Document"] == name]

    for number, image in enumerate(images, 1):
        page_rows = rows[rows["Page"].astype("string") == str(number)]
        flagged = page_rows[
            page_rows["Review"].astype("string").str.match("VERIFY|MISSING", na=False)
        ]
        with st.container(border=True):
            st.markdown(f"#### Page {number} of {len(images)}")
            if len(flagged):
                st.warning(
                    f"HIGHLIGHTED: {len(flagged)} extracted value(s) need review."
                )
                st.dataframe(
                    flagged[["Field", "Value", "Review"]],
                    use_container_width=True,
                    hide_index=True,
                )
            else:
                st.info(
                    "No OCR values are flagged for this page. "
                    "This does not mean the page has been verified."
                )
            st.image(image, use_container_width=True)


# ---------------------------------------------------------------------------
# Document Q&A (retrieval from the currently scanned ZIP)
# ---------------------------------------------------------------------------
def retrieve_qa_evidence(question, documents, max_results=4):
    """Return the best matching source sentences; this is extractive, not an LLM."""
    stop_words = {
        "what",
        "when",
        "where",
        "which",
        "who",
        "whom",
        "whose",
        "why",
        "how",
        "is",
        "are",
        "was",
        "were",
        "the",
        "a",
        "an",
        "and",
        "or",
        "to",
        "of",
        "in",
        "on",
        "for",
        "with",
        "from",
        "by",
        "about",
        "does",
        "do",
        "did",
        "can",
        "could",
        "would",
        "should",
        "please",
        "tell",
        "me",
        "this",
        "that",
        "these",
        "those",
        "it",
        "my",
        "our",
        "their",
    }
    tokens = {
        token
        for token in re.findall(r"[a-zA-Z0-9₹]+", question.lower())
        if len(token) > 1 and token not in stop_words
    }
    if not tokens:
        return []

    candidates = []
    for filename, text in documents.items():
        # Split into sentence-like evidence units, retaining source filename.
        units = re.split(r"(?<=[.!?])\s+|[\n\f]+", text)
        for unit in units:
            unit = re.sub(r"\s+", " ", unit).strip()
            if len(unit) < 12:
                continue
            unit_tokens = set(re.findall(r"[a-zA-Z0-9₹]+", unit.lower()))
            overlap = tokens & unit_tokens
            if not overlap:
                continue
            # Favor multiple question terms and modestly penalize very long passages.
            score = sum(1.0 + (0.4 if len(t) >= 6 else 0.0) for t in overlap)
            score /= 1.0 + max(0, len(unit_tokens) - 30) / 80.0
            candidates.append((score, filename, unit, len(overlap)))

    candidates.sort(key=lambda row: (row[0], row[3]), reverse=True)
    selected = []
    seen = set()
    for score, filename, unit, overlap_count in candidates:
        key = (filename, unit.casefold())
        if key in seen:
            continue
        seen.add(key)
        selected.append(
            {
                "source": filename,
                "evidence": unit,
                "score": round(score, 2),
                "matched_terms": overlap_count,
            }
        )
        if len(selected) >= max_results:
            break
    return selected


def ask_ollama_with_evidence(question, evidence):
    """Answer using remote Ollama while constraining the response to retrieved evidence."""
    base_url = (
        os.environ.get("OLLAMA_BASE_URL", "http://10.22.39.192:11434")
        .strip()
        .rstrip("/")
    )
    model = os.environ.get("OLLAMA_MODEL", "qwen3-vl:8b-instruct").strip()
    if not base_url or not model:
        raise ValueError("OLLAMA_BASE_URL and OLLAMA_MODEL must be configured.")

    source_blocks = []
    for index, item in enumerate(evidence, 1):
        source_blocks.append(
            f"[S{index}] Document: {item['source']}\nEvidence: {item['evidence']}"
        )
    evidence_text = "\n\n".join(source_blocks)[:24000]
    system_prompt = (
        "You are HeronIDP's home-loan document audit assistant. Answer only from "
        "the supplied retrieved document evidence. Do not use outside knowledge or "
        "invent values, dates, parties, or conclusions. If the evidence is missing, "
        "ambiguous, or conflicting, say so clearly and identify what needs manual "
        "verification. Cite every material factual statement using source markers "
        "such as [S1] or [S2]. Distinguish facts from interpretation. Never approve "
        "or reject a loan, and do not present your answer as a final audit decision."
    )
    user_prompt = (
        f"Question: {question}\n\nRetrieved source evidence:\n{evidence_text}\n\n"
        "Provide a concise answer, cite source markers, and state if the evidence "
        "does not support a definitive answer."
    )
    response = requests.post(
        f"{base_url}/api/chat",
        json={
            "model": model,
            "stream": False,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "options": {"temperature": 0.1},
        },
        timeout=(5, 120),
    )
    response.raise_for_status()
    payload = response.json()
    answer = (payload.get("message") or {}).get("content", "").strip()
    if not answer:
        raise RuntimeError("Ollama returned an empty answer.")
    return answer, model


def render_document_qa(prefix=""):
    """Use remote Ollama to answer from retrieved evidence and retain source references."""
    documents = st.session_state.get("qa_documents", {})
    if not documents:
        st.caption("Scan documents to enable questions.")
        return

    model_name = os.environ.get("OLLAMA_MODEL", "qwen3-vl:8b-instruct")
    st.caption(
        f"{len(documents)} scanned document(s) available · AI model: {model_name}"
    )
    question_col, ask_col = st.columns([5, 1], vertical_alignment="bottom")
    with question_col:
        question = st.text_input(
            "Question",
            placeholder="e.g. What is the sanctioned loan amount?",
            key=f"{prefix}document_qa_question",
        )
    with ask_col:
        ask_clicked = st.button(
            "Ask Heron AI",
            type="primary",
            key=f"{prefix}document_qa_submit",
            disabled=not question.strip(),
            use_container_width=True,
        )

    if ask_clicked:
        evidence = retrieve_qa_evidence(question, documents)
        st.session_state["document_qa_results"] = evidence
        st.session_state["document_qa_last_question"] = question
        st.session_state.pop("document_qa_answer", None)
        st.session_state.pop("document_qa_model", None)
        st.session_state.pop("document_qa_error", None)
        if evidence:
            with st.spinner("Heron AI is analysing retrieved document evidence..."):
                try:
                    answer, used_model = ask_ollama_with_evidence(question, evidence)
                    st.session_state["document_qa_answer"] = answer
                    st.session_state["document_qa_model"] = used_model
                except requests.RequestException as exc:
                    logger.exception("Remote Ollama request failed")
                    st.session_state["document_qa_error"] = (
                        f"Could not reach the configured Ollama service ({type(exc).__name__}). "
                        "Check remote server reachability, firewall rules, and OLLAMA_BASE_URL."
                    )
                except Exception as exc:
                    logger.exception("Ask Heron AI failed")
                    st.session_state["document_qa_error"] = (
                        f"AI response could not be generated ({type(exc).__name__})."
                    )

    last_question = st.session_state.get("document_qa_last_question")
    if last_question:
        st.markdown(f"**Question:** {last_question}")
        evidence = st.session_state.get("document_qa_results", [])
        if not evidence:
            st.info("No matching document evidence found. Try different keywords.")
        else:
            answer = st.session_state.get("document_qa_answer")
            if answer:
                st.markdown("**Heron AI answer**")
                st.markdown(answer)
                st.caption(
                    f"Generated by {st.session_state.get('document_qa_model', model_name)} "
                    "using retrieved evidence below."
                )
            elif st.session_state.get("document_qa_error"):
                st.warning(st.session_state["document_qa_error"])
                st.info(
                    "Retrieved evidence is still available below for manual review."
                )

            with st.expander("Retrieved evidence and source references", expanded=True):
                for index, item in enumerate(evidence, 1):
                    st.markdown(f"**[S{index}] {item['source']}**")
                    st.write(item["evidence"])
            st.caption(
                "Verify cited source documents before making lending or compliance decisions. "
                "Heron AI supports review; it does not make the final lending or audit decision."
            )


# ---------------------------------------------------------------------------
# Page
# ---------------------------------------------------------------------------
def render_audit_downloads():
    """Show findings and download buttons once an audit has produced results.

    Expects these session_state keys to be set by the validation/audit steps:
      - "audit_loans":        DataFrame of audited loans
      - "audit_findings":     DataFrame of audit findings
      - "validation_errors":  DataFrame of validation errors
    """
    st.markdown('<div id="downloads"></div>', unsafe_allow_html=True)
    st.subheader("Audit Findings")

    findings = st.session_state.get("audit_findings")
    loans = st.session_state.get("audit_loans")
    errors_df = st.session_state.get("validation_errors")

    if findings is None or not st.session_state.get("scan_pdfs"):
        st.info("Run cross-document checks (Documents tab) to see findings.")
        return
    if loans is None:
        loans = pd.DataFrame([{"Note": "Loan-master audit was not run"}])
    if errors_df is None:
        errors_df = pd.DataFrame([{"Note": "Loan-master validation was not run"}])

    scan_report = st.session_state.get("scan_report")
    extraction = st.session_state.get("extraction_report")
    signature_report = st.session_state.get("signature_report")
    doc_count = (
        len(scan_report)
        if isinstance(scan_report, pd.DataFrame)
        else len(st.session_state.get("scan_pdfs") or {})
    )
    manual_review_count = 0
    if isinstance(scan_report, pd.DataFrame) and "Scan status" in scan_report.columns:
        manual_review_count = int(
            scan_report["Scan status"]
            .astype(str)
            .str.contains("review|manual|fail|error", case=False, na=False)
            .sum()
        )
    critical_count = major_count = 0
    severity_col = next(
        (c for c in findings.columns if "severity" in str(c).lower()), None
    )
    if severity_col:
        severity_values = findings[severity_col].astype(str).str.lower()
        critical_count = int(severity_values.str.contains("critical").sum())
        major_count = int(severity_values.str.contains("major").sum())
    pending_fields = 0
    if isinstance(extraction, pd.DataFrame) and "Review" in extraction.columns:
        pending_fields = int(
            extraction["Review"]
            .astype(str)
            .str.contains(
                "VERIFY|MISSING|NOT DETECTED|NOT EVALUATED|FAILED|MANUAL",
                case=False,
                na=False,
            )
            .sum()
        )
    signature_pending = 0
    if (
        isinstance(scan_report, pd.DataFrame)
        and "Signature status" in scan_report.columns
    ):
        signature_pending = int(
            scan_report["Signature status"]
            .astype(str)
            .str.contains(
                "not assessed|not identified|manual review|required|inconclusive|verify",
                case=False,
                na=False,
            )
            .sum()
        )
    if isinstance(extraction, pd.DataFrame) and "Field" in extraction.columns:
        signature_rows = extraction[
            extraction["Field"]
            .astype(str)
            .str.contains(
                "signature|execution|stamp|ink|specimen", case=False, na=False
            )
        ]
        if "Review" in signature_rows.columns:
            signature_pending = max(
                signature_pending,
                int(
                    signature_rows["Review"]
                    .astype(str)
                    .str.contains(
                        "not evaluated|manual review|required|inconclusive|verify|not detected",
                        case=False,
                        na=False,
                    )
                    .sum()
                ),
            )
    ocr_failures = 0
    if isinstance(scan_report, pd.DataFrame) and not scan_report.empty:
        ocr_failures = int(
            scan_report.astype(str)
            .apply(
                lambda col: col.str.contains(
                    "OCR failed|OCR error|runtime error", case=False, na=False
                )
            )
            .any(axis=1)
            .sum()
        )
    st.markdown("#### Audit summary")
    metric_cols = st.columns(4)
    metrics = [
        ("Documents", doc_count, "all"),
        ("Manual review", manual_review_count, "review"),
        ("Critical findings", critical_count, "critical"),
        ("Major findings", major_count, "major"),
    ]
    for col, (label, value, key_suffix) in zip(metric_cols, metrics):
        with col:
            st.metric(label, value)
            if st.button(f"Filter {label}", key=f"heron_findings_filter_{key_suffix}"):
                st.session_state["_heron_findings_filter"] = key_suffix
    second_cols = st.columns(3)
    for col, (label, value, key_suffix) in zip(
        second_cols,
        [
            ("Pending field verification", pending_fields, "pending_fields"),
            ("Signature review pending", signature_pending, "signature"),
            ("OCR failures", ocr_failures, "ocr"),
        ],
    ):
        with col:
            st.metric(label, value)
            if st.button(f"Filter {label}", key=f"heron_findings_filter_{key_suffix}"):
                st.session_state["_heron_findings_filter"] = key_suffix

    filter_value = st.session_state.get("_heron_findings_filter", "all")
    reset_col, label_col = st.columns([1, 4])
    with reset_col:
        if st.button("Clear filters", key="heron_clear_findings_filter"):
            st.session_state["_heron_findings_filter"] = "all"
            st.rerun()
    with label_col:
        st.caption(f"Findings view: **{filter_value.replace('_', ' ').title()}**")
    shown_findings = findings.copy()
    if filter_value in {"critical", "major"} and severity_col:
        shown_findings = shown_findings[
            shown_findings[severity_col]
            .astype(str)
            .str.contains(filter_value, case=False, na=False)
        ]
    elif filter_value == "review" and "Scan status" in findings.columns:
        shown_findings = shown_findings[
            findings["Scan status"]
            .astype(str)
            .str.contains("review|manual|fail|error", case=False, na=False)
        ]
    elif (
        filter_value == "pending_fields"
        and isinstance(extraction, pd.DataFrame)
        and "Review" in extraction.columns
    ):
        st.dataframe(
            extraction[
                extraction["Review"]
                .astype(str)
                .str.contains(
                    "VERIFY|MISSING|NOT DETECTED|NOT EVALUATED|FAILED|MANUAL",
                    case=False,
                    na=False,
                )
            ],
            use_container_width=True,
            hide_index=True,
        )
    elif filter_value == "signature" and isinstance(signature_report, pd.DataFrame):
        st.dataframe(signature_report, use_container_width=True, hide_index=True)
    elif filter_value == "ocr" and isinstance(scan_report, pd.DataFrame):
        st.dataframe(
            scan_report[
                scan_report.astype(str)
                .apply(
                    lambda col: col.str.contains(
                        "OCR failed|OCR error|runtime error", case=False, na=False
                    )
                )
                .any(axis=1)
            ],
            use_container_width=True,
            hide_index=True,
        )
    finding_search = st.text_input(
        "Search findings",
        key="heron_findings_search",
        placeholder="Search finding text, document, rule…",
    )
    if finding_search.strip():
        shown_findings = shown_findings[
            shown_findings.astype(str)
            .apply(
                lambda col: col.str.contains(
                    finding_search.strip(), case=False, na=False
                )
            )
            .any(axis=1)
        ]
    st.dataframe(shown_findings, use_container_width=True)

    st.download_button(
        "Download audit findings CSV",
        hh.sanitize_frame(findings).to_csv(index=False).encode("utf-8"),
        "audit_findings.csv",
        "text/csv",
    )

    excel_buffer = BytesIO()
    with pd.ExcelWriter(excel_buffer, engine="openpyxl") as writer:
        hh.sanitize_frame(loans).to_excel(
            writer, sheet_name="Audited Loans", index=False
        )
        hh.sanitize_frame(findings).to_excel(
            writer, sheet_name="Audit Findings", index=False
        )
        hh.sanitize_frame(errors_df).to_excel(
            writer, sheet_name="Validation Errors", index=False
        )

    st.download_button(
        "Download Excel audit workbook",
        excel_buffer.getvalue(),
        "home_loan_audit_report.xlsx",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )

    # Report preview and section controls
    st.markdown("#### Final report preview & options")
    opt1, opt2, opt3, opt4 = st.columns(4)
    st.session_state["_heron_report_options"] = {
        "include_evidence": opt1.checkbox(
            "Include evidence", value=True, key="heron_report_include_evidence"
        ),
        "include_field_reviews": opt2.checkbox(
            "Field reviews", value=True, key="heron_report_include_fields"
        ),
        "include_exceptions": opt3.checkbox(
            "Exceptions", value=True, key="heron_report_include_exceptions"
        ),
        "include_history": opt4.checkbox(
            "Audit history", value=True, key="heron_report_include_history"
        ),
    }
    if st.button("Generate report preview", key="heron_generate_report_preview"):
        try:
            preview_pdf = build_final_audit_pdf()
            st.session_state["_heron_report_preview_pdf"] = preview_pdf
            st.session_state["_heron_report_preview_case_id"] = _workflow_case_id()
            try:
                case_id = _workflow_case_id()
                conn = _workflow_db()
                _workflow_event(
                    conn,
                    case_id,
                    _authenticated_identity()[0],
                    "Report preview generated",
                    json.dumps(
                        st.session_state.get("_heron_report_options", {}),
                        sort_keys=True,
                    ),
                )
                conn.commit()
                conn.close()
            except Exception:
                logger.exception("Could not log report preview generation")
            st.success("Report preview generated.")
        except Exception as exc:
            st.error(f"Could not generate report preview: {exc}")
    preview_pdf = st.session_state.get("_heron_report_preview_pdf")
    if st.session_state.get("_heron_report_preview_case_id") != _workflow_case_id():
        preview_pdf = None
        st.session_state.pop("_heron_report_preview_pdf", None)
        st.session_state.pop("_heron_report_preview_case_id", None)
    if preview_pdf:
        try:
            import fitz

            with fitz.open(stream=preview_pdf, filetype="pdf") as preview_doc:
                if len(preview_doc):
                    preview_pix = preview_doc[0].get_pixmap(
                        matrix=fitz.Matrix(1.1, 1.1), alpha=False
                    )
                    st.image(
                        preview_pix.tobytes("png"),
                        caption="Preview — first page of generated report",
                        use_container_width=True,
                    )
        except Exception as exc:
            st.caption(f"PDF preview image unavailable: {exc}")

    # Final PDF report (inventory, findings, field decisions, sign-off and history)
    try:
        version_conn = _workflow_db()
        try:
            case_id = _workflow_case_id()
            frozen = _case_status(version_conn, case_id) == "Approved"
            final_pdf = approved_report(version_conn, case_id) if frozen else None
            if frozen and not final_pdf:
                st.warning(
                    "No report was stored when this case was approved (for example, it was approved "
                    "before v3). The report below is rebuilt now, not the frozen approval record."
                )
                if _authenticated_identity()[2] and st.button(
                    "Store this report as the approved version",
                    key=f"heron_freeze_report_{case_id}",
                ):
                    try:
                        freeze_missing_report(
                            version_conn, case_id, _authenticated_identity()[0]
                        )
                    except Exception as exc:
                        logger.exception("Could not store the approved report")
                        st.error(f"Could not store the report: {exc}")
                    else:
                        st.rerun()
        finally:
            version_conn.close()
        if frozen and final_pdf:
            st.caption("This is the stored report from approval.")
        else:
            final_pdf = build_final_audit_pdf()
        st.download_button(
            "Download final audit report PDF",
            final_pdf,
            "heronidp_final_audit_report.pdf",
            "application/pdf",
            key="heron_final_audit_pdf",
        )
    except Exception as exc:
        final_pdf = None
        st.warning(f"PDF report could not be generated: {exc}")
    render_report_versions(final_pdf)


# ---------------------------------------------------------------------------
# V2: case isolation, record locking, exceptions, reconciliation, reports
# ---------------------------------------------------------------------------
EDITABLE_STATUSES = {"Draft", "Sent Back"}
EXCEPTION_STATUSES = [
    "Open",
    "In Progress",
    "Pending Evidence",
    "Pending Reviewer",
    "Resolved",
    "Closed",
]
DONE_STATUSES = {
    "Resolved",
    "Closed",
    "Waived",
}  # "Waived" exists only in migrated legacy items
EXCEPTION_SEVERITIES = ["Critical", "High", "Medium", "Low", "Informational"]
EXCEPTION_PRIORITIES = ["Urgent", "High", "Medium", "Low"]
EXCEPTION_TEXT_FIELDS = [
    ("title", "Title"),
    ("category", "Category"),
    ("description", "Description / required action"),
    ("source_document", "Source document"),
    ("source_page", "Source page"),
    ("expected_value", "Expected value"),
    ("observed_value", "Observed value"),
    ("variance", "Variance"),
    ("assigned_to", "Assigned reviewer"),
    ("due_date", "Due date (YYYY-MM-DD)"),
    ("evidence_reference", "Evidence reference"),
    ("resolution_notes", "Resolution notes"),
]
_CASE_STATE_KEYS = (
    "scan_report",
    "extraction_report",
    "signature_report",
    "audit_findings",
    "audit_loans",
    "validation_errors",
    "scan_pdfs",
    "qa_documents",
    "qa_document_count",
    "document_qa_results",
    "document_qa_last_question",
    "_heron_source_upload",
    "_heron_doc_type_overrides",
    "_heron_cross_doc_checks_run",
    "_heron_report_preview_pdf",
    "_heron_report_preview_case_id",
    "page_images",
    "page_viewer_document",
    "_heron_pending_source_jump",
    "heron_manual_doc_type_editor",
)

# Optional SAMPLE items. They are created only when the auditor clicks the starter button.
STARTER_EXCEPTIONS = [
    (
        "schedule_variance",
        "Repayment schedule variance",
        "Reconciliation",
        "The reported loan principal is ₹150 crore, while the repayment schedule total is ₹150.04 crore. "
        "The reported variance is ₹0.04 crore, or ₹4 lakh. Required action: verify the individual repayment "
        "instalments against the original agreement and repayment schedule.",
        "",
    ),
    (
        "ocr_pages_2_4",
        "OCR failure",
        "OCR limitation",
        "OCR extraction failed on pages 2, 3, and 4. Required action: manually inspect the original pages "
        "and capture any relevant clauses or financial details.",
        "2-4",
    ),
    (
        "repayment_start",
        "Repayment commencement wording",
        "Contract terms",
        "The extracted repayment commencement wording is ambiguous. Required action: review the original "
        "agreement and confirm the exact repayment commencement period and first repayment date.",
        "",
    ),
    (
        "execution_visual",
        "Manual execution review",
        "Execution",
        "Automated checks did not identify signature evidence. Required action: manually inspect the "
        "execution pages and record the evidence reviewed. Automated absence of signature evidence is not "
        "proof that the document is unsigned.",
        "",
    ),
]


def _utc_now():
    from datetime import datetime

    return datetime.now(UTC).isoformat(timespec="seconds")


def _clear_case_state():
    """Drop every piece of per-case session data before another case is loaded."""
    for key in _CASE_STATE_KEYS:
        st.session_state.pop(key, None)


def _case_status(conn, case_id):
    row = conn.execute(
        "SELECT status FROM audit_cases WHERE case_id=?", (case_id,)
    ).fetchone()
    return row[0] if row and row[0] else "Draft"


def _case_editable(conn, case_id):
    return _case_status(conn, case_id) in EDITABLE_STATUSES


def approval_blockers(conn, case_id):
    """Critical items, beyond cross-document findings, that must block approval."""
    fields = conn.execute(
        """SELECT COUNT(*) FROM field_reviews WHERE case_id=? AND severity='Critical'
        AND COALESCE(decision,'') NOT IN ('Verified','Waived','Not applicable')""",
        (case_id,),
    ).fetchone()[0]
    findings = conn.execute(
        """SELECT COUNT(*) FROM manual_findings WHERE case_id=? AND severity='Critical'
        AND status NOT IN ('Resolved','Closed')""",
        (case_id,),
    ).fetchone()[0]
    marks = ",".join("?" * len(DONE_STATUSES))
    exceptions = conn.execute(
        f"""SELECT COUNT(*) FROM audit_exceptions WHERE case_id=?
        AND severity='Critical' AND status NOT IN ({marks})""",
        (case_id, *DONE_STATUSES),
    ).fetchone()[0]
    return fields, exceptions, findings


def create_exception(conn, case_id, actor, values, starter_key=None):
    """Insert one exception. Returns False if that starter item already exists."""
    if not str(values.get("title", "")).strip():
        raise ValueError("An exception title is required.")
    exception_id = "EXC-" + secrets.token_hex(5).upper()
    now = _utc_now()
    row = {key: str(values.get(key, "")).strip() for key, _ in EXCEPTION_TEXT_FIELDS}
    row.update(
        exception_id=exception_id,
        case_id=case_id,
        starter_key=starter_key,
        severity=values.get("severity", "Medium"),
        priority=values.get("priority", "Medium"),
        status="Open",
        resolution_notes="",
        created_at=now,
        updated_at=now,
        created_by=actor,
    )
    _validate_due_date(row["due_date"])
    cursor = conn.execute(
        f"INSERT INTO audit_exceptions({','.join(row)}) VALUES({','.join('?' * len(row))}) "
        "ON CONFLICT (case_id, starter_key) DO NOTHING",
        list(row.values()),
    )
    if cursor.rowcount:
        _workflow_event(
            conn, case_id, actor, "Exception created", f"{exception_id}: {row['title']}"
        )
    return bool(cursor.rowcount)


def _validate_due_date(text):
    from datetime import date

    if text:
        try:
            date.fromisoformat(text)
        except ValueError:
            raise ValueError("Due date must be a real date in YYYY-MM-DD format.")


def update_exception(conn, case_id, exception_id, actor, values):
    """Update an exception; resolving needs notes, closing needs a prior resolution."""
    old = conn.execute(
        """SELECT status,resolved_by,resolved_at,resolution_notes FROM audit_exceptions
        WHERE case_id=? AND exception_id=?""",
        (case_id, exception_id),
    ).fetchone()
    if not old:
        raise ValueError("Exception not found in this case.")
    row = {key: str(values.get(key, "")).strip() for key, _ in EXCEPTION_TEXT_FIELDS}
    status = values.get("status", old[0])
    if not row["title"]:
        raise ValueError("An exception title is required.")
    if status in DONE_STATUSES and not row["resolution_notes"]:
        raise ValueError(
            "Resolution notes are required to resolve or close an exception."
        )
    if status == "Closed" and old[0] not in DONE_STATUSES:
        raise ValueError("Mark the exception Resolved before closing it.")
    _validate_due_date(row["due_date"])
    now = _utc_now()
    resolved_by, resolved_at = old[1], old[2]
    if status not in DONE_STATUSES:
        resolved_by, resolved_at = "", ""
    elif old[0] not in DONE_STATUSES:
        resolved_by, resolved_at = actor, now
    row.update(
        status=status,
        severity=values.get("severity", "Medium"),
        priority=values.get("priority", "Medium"),
        updated_at=now,
        resolved_by=resolved_by,
        resolved_at=resolved_at,
    )
    conn.execute(
        f"UPDATE audit_exceptions SET {','.join(k + '=?' for k in row)} "
        "WHERE case_id=? AND exception_id=?",
        [*row.values(), case_id, exception_id],
    )
    # The audit trail keeps the earlier resolution even after a reopen.
    _workflow_event(
        conn,
        case_id,
        actor,
        "Exception updated",
        f"{exception_id}: {old[0]} -> {status}; previous resolver={old[1] or '-'}; "
        f"previous notes={old[3] or '-'}",
    )


def create_starter_exceptions(conn, case_id, actor):
    return sum(
        create_exception(
            conn,
            case_id,
            actor,
            {
                "title": title,
                "category": category,
                "description": description,
                "source_page": page,
            },
            starter_key=key,
        )
        for key, title, category, description, page in STARTER_EXCEPTIONS
    )


def _parse_amount(value):
    """Return (Decimal or None, problem or None). Never guesses a figure."""
    from decimal import Decimal, InvalidOperation

    text = "" if value is None else str(value).strip().replace(",", "").replace("₹", "")
    if text.lower() in {"", "nan", "none"}:
        return None, "missing"
    try:
        number = Decimal(text)
    except InvalidOperation:
        return None, "invalid"
    if not number.is_finite():
        return None, "invalid"
    return number, "negative" if number < 0 else None


def _parse_schedule_date(value):
    from datetime import datetime

    text = "" if value is None else str(value).strip()
    if text.lower() in {"", "nan", "none", "nat"}:
        return None, "missing"
    for pattern in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(text, pattern).date(), None
        except ValueError:
            pass
    return None, "invalid"


def reconcile_repayment(principal, rows, reported_total="", tolerance="0"):
    """Compare principal with the instalment rows. Inputs are never altered.

    Variance = scheduled principal total - loan principal.
    With no instalment rows, a typed reported total is compared and labelled as such.
    """
    from decimal import Decimal

    issues, seen, total, count, unusable = [], {}, Decimal(0), 0, 0
    tally = Counter()
    for number, row in enumerate(rows, 1):
        raw_date, raw_amount = row.get("Due date"), row.get("Principal amount")
        due, date_problem = _parse_schedule_date(raw_date)
        amount, amount_problem = _parse_amount(raw_amount)
        if date_problem == "missing" and amount_problem == "missing":
            continue  # completely blank editor row
        count += 1
        if date_problem:
            tally[f"{date_problem}_date"] += 1
            issues.append(f"Row {number}: {date_problem} date.")
        elif due in seen:
            tally["duplicate_date"] += 1
            issues.append(
                f"Row {number}: date {due.isoformat()} duplicates row {seen[due]}."
            )
        else:
            seen[due] = number
        if amount_problem:
            tally[f"{amount_problem}_amount"] += 1
            issues.append(f"Row {number}: {amount_problem} amount.")
        if amount is None or amount < 0:
            unusable += 1
        else:
            total += amount
    basis = "instalment rows"
    if count == 0:
        reported, problem = _parse_amount(reported_total)
        total = reported if problem is None else None
        basis = "reported total (not calculated from instalments)"
    elif unusable == count:
        total = None
    loan, loan_problem = _parse_amount(principal)
    limit, limit_problem = _parse_amount(tolerance)
    if limit_problem:
        limit = Decimal(0)
    variance = percent = None
    if loan is not None and not loan_problem and total is not None:
        variance = total - loan
        if loan != 0:
            percent = variance / loan * 100
    if variance is None or (loan == 0):
        result = "Cannot reconcile: loan principal is missing, zero or invalid, or there is no usable total."
    elif unusable:
        result = f"Incomplete: {unusable} row(s) are excluded from the total."
    elif abs(variance) > limit:
        result = "Variance exceeds tolerance."
    elif tally:
        result = "Totals are within tolerance, but schedule data has issues."
    else:
        result = "Within tolerance."
    return {
        "principal": loan if not loan_problem else None,
        "scheduled_total": total,
        "basis": basis,
        "variance": variance,
        "variance_percent": percent,
        "instalments": count,
        "excluded_rows": unusable,
        "counts": dict(tally),
        "issues": issues,
        "result": result,
    }


def _load_reconciliation(conn, case_id):
    row = conn.execute(
        "SELECT data_json FROM repayment_reconciliation WHERE case_id=?", (case_id,)
    ).fetchone()
    if row:
        return json.loads(row[0])
    data = {
        "unit": "₹ crore",
        "basis": "Sanctioned amount",
        "sanctioned": "",
        "disbursed": "",
        "outstanding": "",
        "reported_total": "",
        "tolerance": "0",
        "notes": "",
        "schedule": [],
    }
    legacy = conn.execute(
        "SELECT loan_amount,schedule_total,tolerance,notes FROM report_reconciliation WHERE case_id=?",
        (case_id,),
    ).fetchone()
    if legacy:  # carried over only when an earlier version explicitly saved it
        data.update(
            sanctioned=str(legacy[0]),
            reported_total=str(legacy[1]),
            tolerance=str(legacy[2]),
            notes=str(legacy[3] or ""),
        )
    return data


def _reconcile_saved(data):
    principal = data[
        "disbursed" if data["basis"] == "Disbursed amount" else "sanctioned"
    ]
    return reconcile_repayment(
        principal, data["schedule"], data["reported_total"], data["tolerance"]
    )


def _reconciliation_rows(data, result):
    def show(value, suffix=""):
        return (
            "Not available"
            if value is None
            else f"{value:,.4f}".rstrip("0").rstrip(".") + suffix
        )

    counts = result["counts"]
    return [
        ["Amount unit", data["unit"]],
        ["Principal basis", data["basis"]],
        ["Sanctioned amount", data["sanctioned"] or "Not entered"],
        ["Disbursed amount", data["disbursed"] or "Not entered"],
        ["Outstanding principal", data["outstanding"] or "Not entered"],
        ["Loan principal used", show(result["principal"])],
        ["Scheduled total", show(result["scheduled_total"])],
        ["Total basis", result["basis"]],
        ["Variance (scheduled - principal)", show(result["variance"])],
        ["Variance percentage", show(result["variance_percent"], "%")],
        ["Instalment rows", result["instalments"]],
        ["Rows excluded from total", result["excluded_rows"]],
        [
            "Missing / invalid dates",
            f"{counts.get('missing_date', 0)} / {counts.get('invalid_date', 0)}",
        ],
        ["Duplicate dates", counts.get("duplicate_date", 0)],
        [
            "Missing / invalid / negative amounts",
            f"{counts.get('missing_amount', 0)} / {counts.get('invalid_amount', 0)} / {counts.get('negative_amount', 0)}",
        ],
        ["Result", result["result"]],
        ["Source notes", data["notes"] or "-"],
    ]


def _render_reconciliation(conn, case_id, actor, writable):
    data = _load_reconciliation(conn, case_id)
    st.caption(
        "Enter source-verified figures in one unit. Blank means not available. Figures are never auto-adjusted."
    )
    key = f"v2_rec_{case_id}"
    units, bases = ["₹ crore", "₹ lakh", "₹"], ["Sanctioned amount", "Disbursed amount"]
    c1, c2 = st.columns(2)
    data["unit"] = c1.selectbox(
        "Amount unit", units, index=units.index(data["unit"]), key=key + "_unit"
    )
    data["basis"] = c2.selectbox(
        "Compare schedule against",
        bases,
        index=bases.index(data["basis"]),
        key=key + "_basis",
    )
    labels = [
        ("sanctioned", "Sanctioned amount"),
        ("disbursed", "Disbursed amount"),
        ("outstanding", "Outstanding principal"),
        ("reported_total", "Reported schedule total"),
        ("tolerance", "Tolerance"),
    ]
    for column, (field, label) in zip(st.columns(5), labels):
        data[field] = column.text_input(label, value=data[field], key=f"{key}_{field}")
    version = st.session_state.get(key + "_version", 0)
    upload = st.file_uploader(
        "Import schedule CSV (columns: Due date, Principal amount)",
        type=["csv"],
        key=key + "_csv",
    )
    if st.button(
        "Load CSV into table (replaces rows; not saved yet)",
        key=key + "_load",
        disabled=upload is None or not writable,
    ):
        try:
            imported = pd.read_csv(upload, dtype=str, keep_default_na=False)
            if not {"Due date", "Principal amount"}.issubset(imported.columns):
                raise ValueError(
                    "The CSV needs 'Due date' and 'Principal amount' columns."
                )
            st.session_state[key + "_draft"] = imported[
                ["Due date", "Principal amount"]
            ].to_dict("records")
            st.session_state[key + "_version"] = version + 1
            st.rerun()
        except (ValueError, UnicodeError) as exc:
            st.error(f"Could not import schedule: {exc}")
    base = pd.DataFrame(
        st.session_state.get(key + "_draft", data["schedule"]),
        columns=["Due date", "Principal amount"],
    ).astype("string")
    edited = st.data_editor(
        base,
        num_rows="dynamic",
        use_container_width=True,
        hide_index=True,
        key=f"{key}_editor_{version}",
        disabled=not writable,
    )
    data["schedule"] = edited.fillna("").to_dict("records")
    data["notes"] = st.text_area(
        "Reconciliation evidence / source notes",
        value=data["notes"],
        key=key + "_notes",
    )
    result = _reconcile_saved(data)
    (st.success if result["result"] == "Within tolerance." else st.warning)(
        result["result"]
    )
    st.dataframe(
        pd.DataFrame(
            _reconciliation_rows(data, result), columns=["Measure", "Value"]
        ).astype(str),
        use_container_width=True,
        hide_index=True,
    )
    for issue in result["issues"]:
        st.write("• " + issue)
    outstanding, outstanding_problem = _parse_amount(data["outstanding"])
    if (
        not outstanding_problem
        and result["principal"] is not None
        and outstanding > result["principal"]
    ):
        st.warning(
            "Outstanding principal is higher than the loan principal used. Verify against the source."
        )
    if st.button(
        "Save reconciliation", type="primary", key=key + "_save", disabled=not writable
    ):
        now = _utc_now()
        conn.execute(
            """INSERT INTO repayment_reconciliation VALUES(?,?,?,?) ON CONFLICT(case_id) DO UPDATE
            SET data_json=excluded.data_json,updated_by=excluded.updated_by,updated_at=excluded.updated_at""",
            (case_id, json.dumps(data, ensure_ascii=False), actor, now),
        )
        _workflow_event(
            conn, case_id, actor, "Repayment reconciliation saved", result["result"]
        )
        conn.commit()
        st.success("Reconciliation saved to this case.")


def _exception_form(prefix, current, writable, editing):
    values = {}
    for field, label in EXCEPTION_TEXT_FIELDS:
        if field == "resolution_notes" and not editing:
            continue
        widget = (
            st.text_area
            if field in {"description", "resolution_notes"}
            else st.text_input
        )
        values[field] = widget(
            label, value=str(current.get(field) or ""), key=f"{prefix}_{field}"
        )
    choices = [
        ("severity", "Severity", EXCEPTION_SEVERITIES),
        ("priority", "Priority", EXCEPTION_PRIORITIES),
    ]
    if editing:
        choices.append(("status", "Status", EXCEPTION_STATUSES))
    for field, label, options in choices:
        value = current.get(field) or ("Open" if field == "status" else "Medium")
        options = options if value in options else options + [value]
        values[field] = st.selectbox(
            label, options, index=options.index(value), key=f"{prefix}_{field}"
        )
    return values


def render_report_followup_register():
    """Exception register and repayment reconciliation for the active case."""
    st.markdown('<div id="report-followup"></div>', unsafe_allow_html=True)
    st.subheader("Report Follow-up & Exception Register")
    if not st.session_state.get("scan_pdfs"):
        st.info("Upload documents or resume a case to use the exception register.")
        return
    case_id = _workflow_case_id()
    actor, can_make, _can_check, _ = _authenticated_identity()
    conn = _workflow_db()
    try:
        _ensure_workflow_case(
            conn,
            case_id,
            st.session_state.get("_heron_last_processed_name", "Loan document set"),
            actor,
        )
        writable = can_make and _case_editable(conn, case_id)
        if not _case_editable(conn, case_id):
            st.info(
                f"Case is {_case_status(conn, case_id)}. The register and reconciliation are read-only."
            )
        if st.button(
            "Create Starter Follow-up Items from Reviewed Report",
            key=f"v2_seed_{case_id}",
            disabled=not writable,
        ):
            added = create_starter_exceptions(conn, case_id, actor)
            conn.commit()
            st.success(
                f"Added {added} sample item(s). Existing items were not duplicated."
            )
        st.caption(
            "Starter items are sample text from one reviewed report, not verified facts about this case."
        )

        with st.expander("Create an exception", expanded=False):
            with st.form(f"v2_new_{case_id}", clear_on_submit=False):
                values = _exception_form(f"v2_new_{case_id}", {}, writable, False)
                submitted = st.form_submit_button(
                    "Create exception", disabled=not writable
                )
            if submitted:
                try:
                    create_exception(conn, case_id, actor, values)
                    conn.commit()
                    st.success("Exception created.")
                except ValueError as exc:
                    st.error(str(exc))

        frame = pd.read_sql_query(
            "SELECT * FROM audit_exceptions WHERE case_id=? ORDER BY created_at,exception_id",
            conn,
            params=(case_id,),
        ).fillna("")
        if frame.empty:
            st.info("No exceptions recorded for this case.")
            return
        outstanding = ~frame["status"].isin(DONE_STATUSES)
        m1, m2, m3 = st.columns(3)
        m1.metric("Outstanding", int(outstanding.sum()))
        m2.metric("Resolved / closed", int((~outstanding).sum()))
        m3.metric(
            "Open critical",
            int((outstanding & (frame["severity"] == "Critical")).sum()),
        )
        f1, f2, f3, f4 = st.columns(4)
        statuses = f1.multiselect(
            "Status", sorted(frame["status"].unique()), key=f"v2_fs_{case_id}"
        )
        priorities = f2.multiselect(
            "Priority", sorted(frame["priority"].unique()), key=f"v2_fp_{case_id}"
        )
        owners = f3.multiselect(
            "Owner",
            sorted(frame["assigned_to"].unique()),
            format_func=lambda v: v or "Unassigned",
            key=f"v2_fo_{case_id}",
        )
        due_by = f4.date_input("Due on or before", value=None, key=f"v2_fd_{case_id}")
        only_open = st.checkbox("Outstanding only", key=f"v2_fx_{case_id}")
        shown = frame[outstanding] if only_open else frame
        for column, chosen in (
            ("status", statuses),
            ("priority", priorities),
            ("assigned_to", owners),
        ):
            if chosen:
                shown = shown[shown[column].isin(chosen)]
        if due_by:
            shown = shown[
                (shown["due_date"] != "") & (shown["due_date"] <= due_by.isoformat())
            ]
        visible = shown.drop(columns=["case_id", "starter_key"])
        st.dataframe(visible, use_container_width=True, hide_index=True)
        st.download_button(
            "Export shown exceptions CSV",
            hh.sanitize_frame(visible).to_csv(index=False).encode("utf-8-sig"),
            f"exceptions_{case_id}.csv",
            "text/csv",
            key=f"v2_csv_{case_id}",
        )

        st.markdown("**Edit, assign, resolve or reopen**")
        records = {r["exception_id"]: r for r in frame.to_dict("records")}
        chosen_id = st.selectbox(
            "Exception",
            list(records),
            key=f"v2_pick_{case_id}",
            format_func=lambda i: (
                f"{records[i]['title']} ({records[i]['status']}) · {i}"
            ),
        )
        with st.form(f"v2_edit_{chosen_id}"):
            values = _exception_form(
                f"v2_edit_{chosen_id}", records[chosen_id], writable, True
            )
            st.caption("To reopen, set the status back to Open or In Progress.")
            submitted = st.form_submit_button("Save exception", disabled=not writable)
        if submitted:
            try:
                update_exception(conn, case_id, chosen_id, actor, values)
                conn.commit()
                st.success("Exception saved.")
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))
    finally:
        conn.close()


def build_final_audit_pdf(conn=None):
    """Printable report: wrapped and escaped text, page numbers and a status stamp.

    Pass the caller's open connection to build the report from data that is not yet committed.
    """
    from xml.sax.saxutils import escape

    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.platypus import (
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )

    case_id = _workflow_case_id()
    options = st.session_state.get("_heron_report_options", {})
    own_connection = conn is None
    if own_connection:
        conn = _workflow_db()
    try:
        case = conn.execute(
            "SELECT status,maker,checker,decision_note,case_name,assigned_to,due_date,updated_at "
            "FROM audit_cases WHERE case_id=?",
            (case_id,),
        ).fetchone()
        case = case or ("Draft", "", "", "", "", "", "", "")
        setting = conn.execute(
            "SELECT setting_value FROM workspace_settings WHERE setting_key='report_template'"
        ).fetchone()
        template = setting[0] if setting else "Standard loan audit"
        exception_only = template == "Exception-only report"

        styles = getSampleStyleSheet()
        cell_style = ParagraphStyle(
            "cell", parent=styles["Normal"], fontSize=7, leading=8.5, wordWrap="CJK"
        )
        small = ParagraphStyle("small", parent=styles["Normal"], fontSize=8, leading=10)

        def text(value, style=cell_style):
            clean = " ".join(str("" if value is None else value).split())
            if len(clean) > 1200:
                clean = clean[:1200] + " [TRUNCATED - see the application record]"
            # The built-in PDF font has no rupee glyph.
            return Paragraph(escape(clean.replace("₹", "Rs ")), style)

        buffer = BytesIO()
        doc = SimpleDocTemplate(
            buffer,
            pagesize=landscape(A4),
            title="HeronIDP Loan Audit Report",
            leftMargin=28,
            rightMargin=28,
            topMargin=34,
            bottomMargin=34,
        )
        story = [
            text(f"HeronIDP — {template}", styles["Title"]),
            text(
                "Verify all source evidence before relying on conclusions. Automated signature checks "
                "are not legal authentication; absence of detected evidence does not show a document is unsigned.",
                small,
            ),
        ]

        def section(title, header, rows, note=""):
            story.extend([Spacer(1, 8), text(title, styles["Heading2"])])
            if note:
                story.append(text(note, small))
            if not rows:
                story.append(text("No records.", small))
                return
            table = Table(
                [[text(h) for h in header]] + [[text(v) for v in r] for r in rows],
                colWidths=[doc.width / len(header)] * len(header),
                repeatRows=1,
            )
            table.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e4e8d9")),
                        ("GRID", (0, 0), (-1, -1), 0.3, colors.grey),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ]
                )
            )
            story.append(table)

        def frame_section(title, frame, wanted=None, note=""):
            if not isinstance(frame, pd.DataFrame) or frame.empty:
                section(title, ["-"], [], note)
                return
            columns = [c for c in (wanted or frame.columns) if c in frame.columns]
            section(title, columns, frame[columns].fillna("").values.tolist(), note)

        def query(sql):
            return pd.read_sql_query(sql, conn, params=(case_id,)).fillna("")

        section(
            "Case details",
            ["Item", "Value"],
            [
                ["Case ID", case_id],
                ["Case name", case[4]],
                ["Status", case[0]],
                ["Assigned reviewer", case[5]],
                ["Due date", case[6]],
                ["Generated (UTC)", _utc_now()],
            ],
        )

        extraction = st.session_state.get("extraction_report")
        scan = st.session_state.get("scan_report")
        if not exception_only:
            frame_section(
                "Document inventory", scan, ["Document", "Document type", "Scan status"]
            )
            if options.get("include_evidence", True):
                frame_section(
                    "Extracted loan fields (unverified OCR output)",
                    extraction,
                    ["Document", "Field", "Value", "Page", "Review"],
                    "Raw OCR output. See the field status table for what has been reviewed.",
                )
                if isinstance(extraction, pd.DataFrame) and not extraction.empty:
                    section(
                        "Field status",
                        [
                            "Document",
                            "Field",
                            "Page",
                            "Extracted value",
                            "Corrected value",
                            "Status",
                        ],
                        field_state_rows(conn, case_id, extraction),
                    )
        if options.get("include_field_reviews", True):
            columns = "document,field_name,page,extracted_value,corrected_value,decision,severity,comment"
            if options.get("include_exceptions", True):
                columns += ",waiver_justification"
            reviews = query(f"SELECT {columns} FROM field_reviews WHERE case_id=?")
            frame_section("Verified fields", reviews[reviews["decision"] == "Verified"])
            frame_section(
                "Other manual review observations",
                reviews[reviews["decision"] != "Verified"],
            )

        data = _load_reconciliation(conn, case_id)
        saved = conn.execute(
            "SELECT 1 FROM repayment_reconciliation WHERE case_id=?", (case_id,)
        ).fetchone()
        section(
            "Repayment reconciliation",
            ["Measure", "Value"],
            _reconciliation_rows(data, _reconcile_saved(data)) if saved else [],
            "Saved figures only.",
        )
        if saved:
            section(
                "Repayment schedule",
                ["Due date", "Principal amount"],
                [
                    [r.get("Due date", ""), r.get("Principal amount", "")]
                    for r in data["schedule"]
                ],
            )
            issues = _reconcile_saved(data)["issues"]
            if issues:
                section("Repayment schedule issues", ["Issue"], [[i] for i in issues])

        findings = st.session_state.get("audit_findings")
        if isinstance(findings, pd.DataFrame) and not findings.empty:
            findings = findings.copy()
            decisions = {
                r[0]: (r[1], r[2])
                for r in conn.execute(
                    "SELECT rule_key,decision,comment FROM rule_reviews WHERE case_id=?",
                    (case_id,),
                )
            }
            if "Rule" in findings.columns:
                findings["Auditor decision"] = [
                    decisions.get(str(r), ("Pending", ""))[0] for r in findings["Rule"]
                ]
                findings["Reviewer comment"] = [
                    decisions.get(str(r), ("", ""))[1] for r in findings["Rule"]
                ]
        frame_section("Automated cross-document findings", findings)
        frame_section(
            "Auditor findings",
            query("""SELECT title AS Title,severity AS Severity,status AS Status,
            description AS Description,source_document||' p.'||source_page AS Source,evidence AS Evidence,
            risk_category AS Risk,recommendation AS Recommendation,responsible_party AS Responsible,
            reviewer_comments AS "Reviewer comments" FROM manual_findings WHERE case_id=? ORDER BY created_at"""),
        )

        if options.get("include_exceptions", True):
            exceptions = query("""SELECT exception_id AS ID,title AS Title,severity AS Severity,status AS Status,
                description AS Description,source_document||' p.'||source_page AS Source,
                'Expected: '||expected_value||' | Observed: '||observed_value||' | Variance: '||variance AS Amounts,
                assigned_to||' '||due_date AS "Owner / due",evidence_reference AS Evidence,
                resolution_notes AS Resolution,resolved_by||' '||resolved_at AS "Resolved by / at"
                FROM audit_exceptions WHERE case_id=? ORDER BY created_at""")
            done = exceptions["Status"].isin(DONE_STATUSES)
            frame_section("Open exceptions", exceptions[~done])
            frame_section("Resolved / closed exceptions", exceptions[done])

        if isinstance(scan, pd.DataFrame) and not scan.empty:
            frame_section(
                "OCR limitations and signature observations",
                scan,
                ["Document", "Scan status", "Signature status"],
                "Missing extraction is not proof that a field or clause is absent.",
            )

        section(
            "Approval details",
            ["Status", "Maker", "Checker", "Decision note", "Case last updated (UTC)"],
            [[case[0], case[1], case[2], case[3], case[7]]],
        )
        if options.get("include_history", True):
            frame_section(
                "Audit history",
                query("""SELECT created_at AS "Time (UTC)",actor_id AS "User",
                action AS "Action",
                COALESCE(details->>'description', details::text) AS "Details"
                FROM audit_events
                WHERE resource_type='loan_case' AND resource_id=?
                ORDER BY created_at, event_id"""),
            )
    finally:
        if own_connection:
            conn.close()

    stamp = "APPROVED" if case[0] == "Approved" else "DRAFT - NOT APPROVED"

    def decorate(canvas, document):
        canvas.saveState()
        canvas.setFont("Helvetica-Bold", 9)
        canvas.drawString(28, document.pagesize[1] - 22, stamp)
        canvas.setFont("Helvetica", 8)
        canvas.drawRightString(
            document.pagesize[0] - 28, 18, f"Case {case_id} | Page {document.page}"
        )
        canvas.restoreState()

    doc.build(story, onFirstPage=decorate, onLaterPages=decorate)
    return buffer.getvalue()


def render_report_versions(pdf_bytes):
    """Keep exact copies of saved reports with author, time and hash."""
    case_id = _workflow_case_id()
    actor = _authenticated_identity()[0]
    conn = _workflow_db()
    try:
        st.markdown("#### Report version history")
        if st.button(
            "Save this report as a new version",
            key=f"v2_version_save_{case_id}",
            disabled=pdf_bytes is None,
        ):
            number = save_report_version(conn, case_id, actor, pdf_bytes)
            conn.commit()
            st.success(f"Saved report version {number}.")
        rows = conn.execute(
            """SELECT version_no,case_status,created_by,created_at,sha256,pdf FROM report_versions
            WHERE case_id=? ORDER BY version_no DESC""",
            (case_id,),
        ).fetchall()
        for number, status, author, created, digest, blob in rows:
            st.download_button(
                f"Download v{number} · {status} · {author} · {created}",
                _unprotect(blob),
                f"audit_report_{case_id}_v{number}.pdf",
                "application/pdf",
                key=f"v2_version_{case_id}_{number}",
            )
            st.caption(f"SHA-256: {digest}")
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# V3: encryption, access control, freezing, manual findings, layout
# ---------------------------------------------------------------------------
ENC_PREFIX = b"HERONENC1:"
FINDING_STATUSES = ["Open", "In Progress", "Resolved", "Closed"]
FINDING_TEXT_FIELDS = [
    ("title", "Finding title"),
    ("description", "Description"),
    ("source_document", "Source document"),
    ("source_page", "Source page"),
    ("evidence", "Evidence"),
    ("risk_category", "Risk category"),
    ("recommendation", "Recommendation"),
    ("responsible_party", "Responsible party"),
    ("reviewer_comments", "Reviewer comments"),
]


def _data_dir():
    configured = os.environ.get("HERON_DATA_DIR", "").strip()
    path = Path(configured) if configured else Path(__file__).resolve().parent
    path.mkdir(parents=True, exist_ok=True)
    return path


def _setup_logging():
    from logging.handlers import RotatingFileHandler

    if any(getattr(h, "_heron", False) for h in logger.handlers):
        return
    handler = RotatingFileHandler(
        _data_dir() / "heronidp.log",
        maxBytes=2_000_000,
        backupCount=5,
        encoding="utf-8",
    )
    handler._heron = True
    handler.addFilter(hh.RedactingFilter())
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    from src.logging_setup import configure_logging

    configure_logging("ui")


def _cipher():
    key = os.environ.get("HERON_DATA_KEY", "").strip()
    if not key:
        return None
    from cryptography.fernet import Fernet

    return Fernet(key.encode("ascii"))


def _protect(data):
    """Encrypt bytes when HERON_DATA_KEY is set; otherwise return them unchanged."""
    cipher = _cipher()
    return ENC_PREFIX + cipher.encrypt(data) if cipher else data


def _protect_upload(data):
    """Malware-scan an uploaded file (fail-closed in production), then encrypt it."""
    from src.security import malware_scan

    try:
        verdict = malware_scan.scan_data(bytes(data))
    except malware_scan.ScanUnavailable as exc:
        raise RuntimeError(f"Upload rejected: malware scanner unavailable ({exc})")
    if verdict.status == "INFECTED":
        raise RuntimeError("Upload rejected: malware detected")
    return _protect(data)


def _unprotect(data):
    data = bytes(data)
    if not data.startswith(ENC_PREFIX):
        return data  # written before encryption was switched on
    cipher = _cipher()
    if cipher is None:
        raise RuntimeError(
            "This data is encrypted. Set HERON_DATA_KEY to the original key."
        )
    return cipher.decrypt(data[len(ENC_PREFIX) :])


def _protect_text(text):
    return _protect(text.encode("utf-8")).decode("utf-8")


def _unprotect_text(text):
    return _unprotect((text or "").encode("utf-8")).decode("utf-8")


def production_config_errors():
    """Reasons the app must not start when HERON_ENV=production."""
    from config.settings import get_settings

    if get_settings().environment != "production":
        return []

    errors = []

    if DEV_MODE:
        errors.append("HERONIDP_DEV_MODE must be off.")
    for name, value in (
        ("HERON_AUTH_BASE", AUTH_BASE),
        ("HERON_REDIRECT_URI", REDIRECT_URI),
    ):
        if not value.startswith("https://"):
            errors.append(f"{name} must use https.")
    from urllib.parse import urlparse

    api = urlparse(API_BASE)
    if api.scheme != "https" and (api.hostname or "") not in {
        "localhost",
        "127.0.0.1",
        "::1",
    }:
        errors.append(
            "HERON_API_BASE must use https unless it is on this machine (localhost)."
        )
    try:
        if _cipher() is None:
            errors.append("HERON_DATA_KEY is required.")
    except Exception:
        errors.append(
            "HERON_DATA_KEY is not a valid key, or 'cryptography' is not installed."
        )
    # Demo bypasses, AI endpoint transport and key presence (heron_hardening).
    for extra in hh.production_errors({**os.environ, "HERON_ENV": "production"}):
        if extra not in errors:
            errors.append(extra)
    if DEMO_ALLOW_ALL_CASES or DEMO_ALL_CASES_USER:
        errors.append("Demo all-cases access must be disabled.")
    return errors


def _check_upload_size(total_bytes, file_count):
    if total_bytes > MAX_UNPACKED_BYTES:
        raise ValueError(
            f"The batch exceeds the {MAX_UNPACKED_BYTES // (1024 * 1024)} MB limit."
        )
    if file_count > MAX_ZIP_FILES:
        raise ValueError(f"The batch contains more than {MAX_ZIP_FILES} files.")


def can_view_case(conn, case_id):
    """Check case visibility using development or production access rules."""

    # Local Developer Mode: allow viewing all audit cases,
    # including newly created cases not yet stored in the database.
    if DEV_MODE:
        return True

    if DEMO_ALLOW_ALL_CASES:
        return True

    row = conn.execute(
        "SELECT maker, assigned_to FROM audit_cases WHERE case_id=?", (case_id,)
    ).fetchone()

    if row is None:
        return False

    actor, _can_make, can_check, claims = _authenticated_identity()

    if DEMO_ALL_CASES_USER and actor.strip().casefold() == DEMO_ALL_CASES_USER:
        return True

    if can_check or "admin" in claims.split():
        return True

    return actor.casefold() in {str(v or "").strip().casefold() for v in row}


def _load_snapshot(conn, case_id):
    row = conn.execute(
        "SELECT snapshot_json FROM audit_cases WHERE case_id=?", (case_id,)
    ).fetchone()
    return json.loads(_unprotect_text(row[0]) or "{}") if row else {}


def _read_case_documents(conn, case_id):
    """Load stored documents and reject any whose hash no longer matches."""
    row = conn.execute(
        "SELECT documents_json FROM audit_cases WHERE case_id=?", (case_id,)
    ).fetchone()
    folder = _data_dir() / "heronidp_case_files" / case_id
    documents, problems = {}, []
    for item in json.loads((row[0] if row else "") or "[]"):
        path = folder / Path(item.get("stored_name", "")).name
        if not path.is_file():
            problems.append(f"{item.get('name')}: stored file is missing")
            continue
        payload = _unprotect(path.read_bytes())
        if item.get("sha256") and hashlib.sha256(payload).hexdigest() != item["sha256"]:
            problems.append(f"{item.get('name')}: integrity check failed")
            continue
        documents[item["name"]] = payload
    return documents, problems


def _apply_snapshot(snapshot):
    for key, value in snapshot.items():
        if isinstance(value, dict) and "records" in value and "columns" in value:
            st.session_state[key] = pd.DataFrame(
                value["records"], columns=value["columns"]
            )
    if snapshot.get("qa_documents"):
        st.session_state["qa_documents"] = snapshot["qa_documents"]


def enforce_case_rules():
    """Check access, and show only the stored record while a case is locked."""
    if not st.session_state.get("scan_pdfs"):
        return
    case_id = _workflow_case_id()
    conn = _workflow_db()
    try:
        if not can_view_case(conn, case_id):
            _clear_case_state()
            st.session_state.pop("_heron_resumed_case_id", None)
            st.info(
                "Access restricted: This audit case is not available under your current access permissions. Please contact your authorised administrator if access is required."
            )
            st.stop()
        if _case_editable(conn, case_id):
            return
        snapshot = _load_snapshot(conn, case_id)
        for key in (
            "scan_report",
            "extraction_report",
            "signature_report",
            "audit_findings",
            "audit_loans",
            "validation_errors",
            "qa_documents",
            "_heron_source_upload",
        ):
            st.session_state.pop(key, None)
        _apply_snapshot(snapshot)
        documents, problems = _read_case_documents(conn, case_id)
        st.session_state["scan_pdfs"] = documents or st.session_state["scan_pdfs"]
        st.session_state["_heron_resumed_case_id"] = case_id
        for problem in problems:
            st.error(problem)
    finally:
        conn.close()


def save_report_version(conn, case_id, actor, pdf_bytes):
    number = conn.execute(
        "SELECT COALESCE(MAX(version_no),0)+1 FROM report_versions WHERE case_id=?",
        (case_id,),
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO report_versions VALUES(?,?,?,?,?,?,?)",
        (
            case_id,
            number,
            hashlib.sha256(pdf_bytes).hexdigest(),
            _protect(pdf_bytes),
            _case_status(conn, case_id),
            actor,
            _utc_now(),
        ),
    )
    _workflow_event(conn, case_id, actor, "Report version saved", f"version {number}")
    return number


def approved_report(conn, case_id):
    row = conn.execute(
        """SELECT pdf FROM report_versions WHERE case_id=? AND case_status='Approved'
        ORDER BY version_no DESC LIMIT 1""",
        (case_id,),
    ).fetchone()
    return _unprotect(row[0]) if row else None


def unresolved_critical_findings(conn, case_id, findings):
    """Number of critical cross-document findings that no auditor has resolved.

    A rule decision saved by the auditor overrides the status column of the stored finding."""
    if not isinstance(findings, pd.DataFrame) or findings.empty:
        return 0
    severity_col = next(
        (c for c in findings.columns if "severity" in str(c).lower()), None
    )
    if not severity_col:
        return 0
    decision_col = next(
        (
            c
            for c in findings.columns
            if any(
                t in str(c).lower()
                for t in ("auditor decision", "status", "resolution")
            )
        ),
        None,
    )
    rule_col = next(
        (
            c
            for c in findings.columns
            if str(c).lower() in {"rule", "rule name", "check"}
        ),
        None,
    )
    saved = {
        str(r[0]): str(r[1]).lower()
        for r in conn.execute(
            "SELECT rule_key,decision FROM rule_reviews WHERE case_id=?", (case_id,)
        ).fetchall()
    }
    critical = (
        findings[severity_col]
        .astype(str)
        .str.contains("critical", case=False, na=False)
    )
    open_count = 0
    for index, row in findings.iterrows():
        if not bool(critical.loc[index]):
            continue
        decision = str(row.get(decision_col, "")).lower() if decision_col else ""
        if rule_col:
            decision = saved.get(str(row.get(rule_col, "")), decision)
        open_count += decision not in {"resolved", "verified", "closed", "waived"}
    return open_count


def _stored_findings(conn, case_id):
    """Cross-document findings from the stored record, or None if the checks were never run."""
    value = _load_snapshot(conn, case_id).get("audit_findings")
    if isinstance(value, dict) and "records" in value and "columns" in value:
        return pd.DataFrame(value["records"], columns=value["columns"])
    return None


def approve_case(conn, case_id, actor, note):
    """Approve a case and store its frozen report in ONE transaction.

    Either the approval and the report are both saved, or neither is. A crash or an error
    leaves the case exactly as it was. The rules are enforced here, not only on the button."""
    enforce_case_rules()  # a submitted case is already locked, so this loads the stored record
    # the row lock is taken below with SELECT ... FOR UPDATE
    saved_options = st.session_state.get("_heron_report_options")
    started = False
    try:
        previous = conn.execute(
            "SELECT status,maker FROM audit_cases WHERE case_id=? FOR UPDATE",
            (case_id,),
        ).fetchone()
        if not previous or previous[0] not in {"Under Review", "Submitted for Checker"}:
            raise ValueError("Only a submitted case can be approved.")
        if actor.casefold() == str(previous[1] or "").casefold():
            raise ValueError("The maker cannot approve their own case.")
        hh.validate_transition(
            previous[0], "Approved", actor, previous[1], _authenticated_identity()[2]
        )
        findings = _stored_findings(conn, case_id)
        if findings is None:
            raise ValueError("The cross-document checks were not run for this case.")
        if unresolved_critical_findings(conn, case_id, findings):
            raise ValueError(
                "Unresolved critical cross-document findings block approval."
            )
        if any(approval_blockers(conn, case_id)):
            raise ValueError("Open critical items block approval.")
        changed = conn.execute(
            "UPDATE audit_cases SET status='Approved',checker=?,updated_at=?,decision_note=? "
            "WHERE case_id=? AND status IN ('Under Review','Submitted for Checker')",
            (actor, _utc_now(), note, case_id),
        ).rowcount
        if changed != 1:
            raise ValueError(
                "The case was changed by someone else. Reload it and try again."
            )
        started = True
        _workflow_event(conn, case_id, actor, "Audit approved / signed off", note)
        st.session_state[
            "_heron_report_options"
        ] = {}  # approval report includes every section
        save_report_version(conn, case_id, actor, build_final_audit_pdf(conn))
        conn.commit()
    except Exception:
        conn.rollback()
        if started:
            _workflow_event(
                conn,
                case_id,
                actor,
                "Approval failed",
                "The approved report could not be saved, so nothing was approved.",
            )
            conn.commit()
        raise
    finally:
        if saved_options is not None:
            st.session_state["_heron_report_options"] = saved_options


def freeze_missing_report(conn, case_id, actor):
    """Store the report for an approved case that has none (approved before v3).

    The report is rebuilt from the locked record, and the history shows it was stored later."""
    enforce_case_rules()
    conn.execute("SELECT 1 FROM audit_cases WHERE case_id=? FOR UPDATE", (case_id,))
    saved_options = st.session_state.get("_heron_report_options")
    try:
        if _case_status(conn, case_id) != "Approved":
            raise ValueError("Only an approved case can have its report stored.")
        if conn.execute(
            "SELECT 1 FROM report_versions WHERE case_id=? AND case_status='Approved'",
            (case_id,),
        ).fetchone():
            raise ValueError("An approved report is already stored for this case.")
        _workflow_event(
            conn,
            case_id,
            actor,
            "Approved report stored later",
            "No report was stored when the case was approved; rebuilt from the locked record.",
        )
        st.session_state["_heron_report_options"] = {}
        save_report_version(conn, case_id, actor, build_final_audit_pdf(conn))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        if saved_options is not None:
            st.session_state["_heron_report_options"] = saved_options


def field_state(extracted, corrected, decision):
    """Describe what is known about a field value. Missing never means 'does not exist'."""
    if decision == "Not applicable":
        return "Not applicable (reviewed)"
    if decision == "Verified":
        return "Verified (corrected)" if str(corrected or "").strip() else "Verified"
    if str(corrected or "").strip():
        return "User-corrected, unverified"
    text = str(extracted or "").strip().lower()
    if text in {"", "nan", "none"} or text.startswith(("not found", "not detected")):
        return "Missing"
    if text.startswith(("not applicable", "not separately", "not evaluated")):
        return "Unverified"
    return "Extracted, unverified"


def field_state_rows(conn, case_id, extraction):
    reviews = {
        r[0]: (r[1], r[2])
        for r in conn.execute(
            "SELECT review_key,corrected_value,decision FROM field_reviews WHERE case_id=?",
            (case_id,),
        )
    }
    rows = []
    for _, row in extraction.iterrows():
        values = [str(row.get(c, "")) for c in ("Document", "Field", "Page", "Value")]
        corrected, decision = reviews.get(
            _review_key(values[0], values[1], values[2], values[3]), ("", "Pending")
        )
        rows.append(
            [
                values[0],
                values[1],
                values[2],
                values[3],
                corrected or "",
                field_state(values[3], corrected, decision),
            ]
        )
    return rows


def save_manual_finding(conn, case_id, actor, values, finding_id=None):
    row = {key: str(values.get(key, "")).strip() for key, _ in FINDING_TEXT_FIELDS}
    row.update(
        severity=values.get("severity", "Medium"),
        status=values.get("status", "Open"),
        updated_by=actor,
        updated_at=_utc_now(),
    )
    if not row["title"]:
        raise ValueError("A finding title is required.")
    if row["status"] in {"Resolved", "Closed"} and not row["reviewer_comments"]:
        raise ValueError("Add reviewer comments before resolving or closing a finding.")
    if finding_id is None:
        finding_id = "FND-" + secrets.token_hex(5).upper()
        row.update(
            finding_id=finding_id,
            case_id=case_id,
            created_by=actor,
            created_at=row["updated_at"],
        )
        conn.execute(
            f"INSERT INTO manual_findings({','.join(row)}) VALUES({','.join('?' * len(row))})",
            list(row.values()),
        )
        old_status = "new"
    else:
        old = conn.execute(
            "SELECT status,severity,reviewer_comments FROM manual_findings WHERE case_id=? AND finding_id=?",
            (case_id, finding_id),
        ).fetchone()
        if not old:
            raise ValueError("Finding not found in this case.")
        old_status = f"{old[0]} / {old[1]} / comments: {old[2] or '-'}"
        conn.execute(
            f"UPDATE manual_findings SET {','.join(k + '=?' for k in row)} WHERE case_id=? AND finding_id=?",
            [*row.values(), case_id, finding_id],
        )
    _workflow_event(
        conn,
        case_id,
        actor,
        "Manual finding saved",
        f"{finding_id}: {row['status']} / {row['severity']} (before: {old_status})",
    )
    return finding_id


def render_manual_findings():
    st.subheader("Automated audit findings")

    automated = st.session_state.get("audit_findings")
    extraction = st.session_state.get("extraction_report")
    if isinstance(automated, pd.DataFrame) and not automated.empty:
        scope = (
            automated["Scope"]
            if "Scope" in automated.columns
            else pd.Series("Cross-document", index=automated.index)
        )
        groups = [
            (
                "Cross-document comparison findings",
                automated[scope.ne("Single document")],
            ),
            (
                "Single-document extraction findings",
                automated[scope.eq("Single document")],
            ),
        ]
        for heading, frame in groups:
            st.markdown(f"#### {heading}")
            if frame.empty:
                st.caption("None.")
                continue
            st.dataframe(frame, use_container_width=True, hide_index=True)
            for _, finding in frame.iterrows():
                field_name = str(finding.get("Field", "Audit finding"))
                result = str(finding.get("Result", "Review"))
                with st.expander(f"{field_name} — {result}", expanded=False):
                    st.write("**Rule:**", finding.get("Rule", ""))
                    st.write("**Severity:**", finding.get("Severity", "Review"))
                    st.write("**Finding:**", finding.get("Details", ""))
                    if finding.get("Documents"):
                        st.write("**Documents:**", finding.get("Documents"))
                    evidence = str(finding.get("Source evidence", "") or "")
                    if evidence:
                        st.write(
                            "**Source evidence (document | page | extracted text):**"
                        )
                        for part in evidence.split(" || "):
                            st.write("• " + part)
                    elif (
                        isinstance(extraction, pd.DataFrame)
                        and "Field" in extraction.columns
                    ):
                        matched = extraction[
                            extraction["Field"].map(canonical_field_of) == field_name
                        ]
                        for _, evidence_row in matched.iterrows():
                            st.write(
                                f"• {evidence_row.get('Document', '')} | page "
                                f"{evidence_row.get('Page', 'n/a')} | {evidence_row.get('Value', '')}"
                            )
                    st.write(
                        "**Recommended action:**",
                        finding.get("Recommended action")
                        or "Verify the extracted information against the original document.",
                    )
    else:
        st.info("No automated findings are available yet. Scan documents first.")


_STRUCTURED_FINDINGS_READY = False


def _structured_findings_engine():
    """SQLAlchemy engine for the structured findings service (same PostgreSQL database)."""
    return _cached_findings_engine(_workflow_db_url().replace("postgresql://", "postgresql+psycopg://", 1))


@st.cache_resource(show_spinner=False)
def _cached_findings_engine(url: str):
    from sqlalchemy import create_engine

    return create_engine(url, pool_pre_ping=True, pool_size=2, max_overflow=2)


def _structured_findings_available() -> bool:
    """True once migration e8b5c2d91f47 is in place. Until then the section explains itself and
    the rest of the application behaves exactly as before; the UI never runs DDL."""
    global _STRUCTURED_FINDINGS_READY
    if _STRUCTURED_FINDINGS_READY:
        return True
    from src.findings.ui_panel import structured_schema_ready

    _STRUCTURED_FINDINGS_READY = structured_schema_ready(_structured_findings_engine())
    return _STRUCTURED_FINDINGS_READY


def render_structured_findings():
    """Reviewed findings with evidence and maker-checker workflow (see src.findings.ui_panel)."""
    from src.findings.ui_panel import render_findings_panel

    st.subheader("Reviewed findings")
    if not st.session_state.get("scan_pdfs") and not st.session_state.get("_heron_resumed_case_id"):
        st.info("Upload documents or resume a case to see its reviewed findings.")
        return
    if not _structured_findings_available():
        st.info(
            "Reviewed findings with evidence and maker-checker workflow are available once database "
            "migration e8b5c2d91f47 has been applied by an administrator. Existing manual findings below "
            "are unaffected."
        )
        return
    case_id = _workflow_case_id()
    user, can_make, can_check, _ = _authenticated_identity()
    conn = _workflow_db()
    try:
        entitled = can_view_case(conn, case_id)
    finally:
        conn.close()
    render_findings_panel(
        _structured_findings_engine(), case_id=case_id, user=user,
        can_make=can_make, can_check=can_check, entitled=bool(entitled),
    )


def render_reconciliation_tab():
    st.subheader("Repayment schedule reconciliation")
    if not st.session_state.get("scan_pdfs"):
        st.info("Upload documents or resume a case to reconcile a repayment schedule.")
        return
    case_id = _workflow_case_id()
    actor, can_make, _, _ = _authenticated_identity()
    conn = _workflow_db()
    try:
        _ensure_workflow_case(
            conn,
            case_id,
            st.session_state.get("_heron_last_processed_name", "Loan document set"),
            actor,
        )
        _render_reconciliation(
            conn, case_id, actor, can_make and _case_editable(conn, case_id)
        )
    finally:
        conn.close()


def render_case_header():
    """Summary strip for the active case."""
    if not st.session_state.get("scan_pdfs"):
        st.info(
            "No active case. Upload documents in the Documents tab, or resume a case from Overview."
        )
        return
    case_id = _workflow_case_id()
    conn = _workflow_db()
    try:
        row = conn.execute(
            """SELECT borrower_masked,loan_reference,case_name,status,assigned_to,due_date
            FROM audit_cases WHERE case_id=?""",
            (case_id,),
        ).fetchone()
        if not row:
            return
        critical = sum(approval_blockers(conn, case_id))
    finally:
        conn.close()
    with st.container(border=True):
        items = [
            ("Borrower (masked)", row[0] or "Not extracted"),
            ("Case reference", row[1] or row[2] or case_id),
            ("Status", row[3]),
            ("Reviewer", row[4] or "Unassigned"),
            ("Due date", row[5] or "Not set"),
            ("Open critical items", critical),
        ]
        for column, (label, value) in zip(st.columns([1.3, 1.5, 1, 1, 1, 1]), items):
            column.caption(label)
            column.text(str(value))


def dashboard_extras(conn, case_id):
    """Loan amount, findings, exceptions and review progress for one dashboard row."""
    try:
        snapshot = _load_snapshot(conn, case_id)
    except Exception:
        logger.exception("Could not read a case snapshot")
        snapshot = {}
    fields = snapshot.get("extraction_report", {}).get("records", [])
    amount = next(
        (
            str(r.get("Value", ""))
            for r in fields
            if str(r.get("Field", "")).strip().lower() == "loan amount"
        ),
        "",
    )
    reviewed = conn.execute(
        """SELECT COUNT(*) FROM field_reviews WHERE case_id=?
        AND decision IN ('Verified','Waived','Not applicable')""",
        (case_id,),
    ).fetchone()[0]
    manual = conn.execute(
        "SELECT COUNT(*) FROM manual_findings WHERE case_id=?", (case_id,)
    ).fetchone()[0]
    if _structured_findings_available():
        # Reviewed findings are counted alongside manual ones; rejected ones are not open findings.
        manual += conn.execute(
            "SELECT COUNT(*) FROM audit_findings WHERE audit_case_id=? AND review_status<>'REJECTED'",
            (case_id,),
        ).fetchone()[0]
    counts = dict(
        conn.execute(
            "SELECT status,COUNT(*) FROM audit_exceptions WHERE case_id=? GROUP BY status",
            (case_id,),
        ).fetchall()
    )
    done = sum(v for k, v in counts.items() if k in DONE_STATUSES)
    total = len(fields)
    return {
        "Loan amount (unverified)": amount or "—",
        "Fields reviewed": f"{min(reviewed, total)}/{total}",
        "Review progress %": round(100 * min(reviewed, total) / total) if total else 0,
        "Findings": len(snapshot.get("audit_findings", {}).get("records", [])) + manual,
        "Open exceptions": sum(counts.values()) - done,
        "Resolved exceptions": done,
    }


def system_status_label():
    try:
        conn = _workflow_db()
        conn.execute("SELECT 1")
        conn.close()
    except Exception:
        logger.exception("Database check failed")
        return "● Database unavailable"
    ocr = "Tesseract found" if find_tesseract_executable() else "Tesseract not found"
    return f"● Database OK · {ocr}"


def render_document_quality():
    """Integrity/readability of each uploaded PDF (read-only; originals untouched)."""
    pdfs = st.session_state.get("scan_pdfs") or {}
    if not pdfs:
        return
    from src.documents import pdf_quality as pq

    contents = {n: (c.encode("utf-8") if isinstance(c, str) else bytes(c)) for n, c in pdfs.items()}
    rows = []
    for name, content in contents.items():
        a = pq.assess_pdf(content)
        rows.append(
            {
                "Document": name,
                "Status": a.status,
                "Verdict": a.verdict,
                "Pages": a.page_count,
                "Readability": a.readability,
                "Missing pages": ", ".join(map(str, a.missing_pages)),
                "Tables": sum(p.tables for p in a.pages),
                "Usable as evidence": "Yes" if a.usable_as_evidence else "No - review",
                "Problems": "; ".join(a.problems),
                "SHA-256": a.sha256,
            }
        )
    with st.expander("Document quality and integrity", expanded=any(r["Usable as evidence"] != "Yes" for r in rows)):
        st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
        for group in pq.find_duplicate_documents(contents):
            st.warning("Identical files (same SHA-256): " + ", ".join(group))
        st.caption("Unreadable, damaged or incomplete documents are never treated as verified evidence.")


def render_calculation_check():
    """Independent EMI / LTV / fee check of extracted values. Never edits extracted data."""
    report = st.session_state.get("extraction_report")
    if not isinstance(report, pd.DataFrame) or not {"Field", "Value"}.issubset(report.columns):
        return
    from decimal import Decimal

    from src.audit_engine import loan_calc as lc

    def pick(label):
        for _, row in report.iterrows():
            v = str(row.get("Value", "")).strip()
            if row.get("Field") == label and v and not v.lower().startswith("not found"):
                return v, row
        return None, None

    amount_txt, amount_row = pick("Loan amount")
    rate_txt, _ = pick("Interest rate / ROI")
    tenure_txt, _ = pick("Loan tenure")
    emi_txt, emi_row = pick("EMI")
    with st.expander("Independent calculation check", expanded=False):
        if not (amount_txt and rate_txt and tenure_txt and emi_txt):
            st.info("Loan amount, interest rate, tenure and EMI must all be extracted to verify the EMI.")
            return
        tol = st.text_input(
            "Tolerance (INR)", value="1.00", key="heron_calc_tolerance",
            help="Proposed default; the approved tolerance must be set by the business.",
        )
        try:
            principal, rate = _parse_money(amount_txt), _parse_rate(rate_txt)
            months, emi = _parse_tenure_months(tenure_txt), _parse_money(emi_txt)
            evidence = {
                "document": str(emi_row.get("Document", emi_row.get("Source", ""))) if emi_row is not None else "",
                "page": str(emi_row.get("Page", "")) if emi_row is not None else "",
                "text": emi_txt,
            }
            results = lc.verify_loan_terms(
                {"principal": str(principal), "annual_rate": str(rate), "tenure_months": str(months), "emi": str(emi)},
                evidence={"emi": evidence},
                tolerance=Decimal(tol),
            )
        except Exception as exc:
            st.error(f"Calculation check could not run: {exc.__class__.__name__}")
            return
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Field": v.field.upper(),
                        "Extracted": str(v.extracted),
                        "Calculated": str(v.calculated),
                        "Difference": str(v.difference),
                        "Result": v.result,
                        "Method": v.method,
                        "Source": f"{evidence['document']} p.{evidence['page']}".strip(),
                    }
                    for v in results
                ]
            ),
            use_container_width=True,
            hide_index=True,
        )
        st.caption(
            "Monthly reducing-balance assumption, no broken-period interest. A discrepancy is a lead for the "
            "reviewer, not a finding; extracted values are not changed."
        )


def render_audit_dashboard():
    """Read-only audit-event dashboard. Checkers/admins may query all activity;
    everyone else sees only the current case. There is no edit or delete control."""
    from src.reporting import audit_history as ah

    _name, _maker, is_checker, _roles = _authenticated_identity()
    privileged = bool(is_checker)
    case_id = _workflow_case_id()
    st.caption(
        "Audit events are append-only. "
        + ("You may view all activity." if privileged else "You can view activity for the current case only.")
    )
    c1, c2, c3 = st.columns(3)
    actor = c1.text_input("User", key="heron_ad_user") if privileged else ""
    case_filter = c2.text_input("Case ID", value=case_id, key="heron_ad_case") if privileged else case_id
    categories = c3.multiselect("Event type", list(ah.CATEGORIES), key="heron_ad_cats")
    d1, d2, d3 = st.columns(3)
    date_from = d1.date_input("From (UTC)", value=None, key="heron_ad_from")
    date_to = d2.date_input("To (UTC)", value=None, key="heron_ad_to")
    outcome = d3.selectbox("Outcome", ["", "success", "denied", "failure"], key="heron_ad_out")
    try:
        conn = _workflow_db()
        events = ah.fetch_events(
            conn,
            ah.Filters(
                actor=actor or None,
                case_id=(case_filter or None) if privileged else case_id,
                categories=tuple(categories),
                outcome=outcome or None,
                date_from=date_from,
                date_to=date_to,
            ),
            limit=500,
        )
        conn.close()
    except Exception:
        logger.exception("Audit dashboard query failed")
        st.error("The audit trail could not be loaded.")
        return
    summary = ah.summarise(events)
    m1, m2, m3 = st.columns(3)
    m1.metric("Events shown", summary["total"])
    m2.metric("Users", len(summary["by_user"]))
    m3.metric("Failed logins", summary["failed_logins"])
    if not events:
        st.info("No audit events match these filters.")
        return
    frame = pd.DataFrame(
        [
            {
                "Time (UTC)": e["created_at"].astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S"),
                "User": e["actor_id"],
                "Type": e["category"],
                "Action": e["action"],
                "Case / resource": e["resource_id"],
                "Outcome": e["outcome"],
                "Details": (e["details"] or {}).get("description", "") if isinstance(e["details"], dict) else str(e["details"]),
            }
            for e in events
        ]
    )
    st.dataframe(hh.sanitize_frame(frame), use_container_width=True, hide_index=True)
    st.download_button(
        "Download audit history CSV",
        ah.to_csv(events),
        "audit_history.csv",
        "text/csv",
        key="heron_ad_csv",
    )


def render_workspace_tabs():
    """Tabbed layout. Execution order differs from tab order so summaries are current."""
    header_slot = st.container()
    names = [
        "Overview",
        "Documents",
        "Field Review",
        "Reconciliation",
        "Findings & Exceptions",
        "Approval",
        "Reports",
        "Audit Trail",
    ]
    tabs = dict(
        zip(names, st.tabs(names, key="heron_workspace_tabs", on_change="rerun"))
    )
    with tabs["Documents"]:
        st.markdown('<div id="heron-nav-documents"></div>', unsafe_allow_html=True)
        render_task_workspace()
    enforce_case_rules()
    with tabs["Documents"]:
        scan_report = st.session_state.get("scan_report")
        selected_type = st.session_state.get("_heron_selected_document_type")
        if scan_report is not None:
            st.subheader("Document scan report")
            shown = scan_report
            pattern = _document_type_pattern(selected_type) if selected_type else None
            if pattern and "Document type" in scan_report.columns:
                shown = scan_report[
                    scan_report["Document type"]
                    .astype(str)
                    .str.contains(pattern, case=False, na=False, regex=True)
                ]
                st.caption(
                    f"Showing {len(shown)} of {len(scan_report)} scanned files for {selected_type}."
                )
            st.dataframe(shown, use_container_width=True)
            st.download_button(
                "Download scan report CSV",
                hh.sanitize_frame(scan_report).to_csv(index=False).encode("utf-8"),
                "document_scan_report.csv",
                "text/csv",
            )
        render_extraction_report()
        render_document_quality()
        render_calculation_check()
        st.subheader("Signature evidence")
        render_signature_report()
        with st.expander("Page-by-page review", expanded=False):
            render_page_viewer()
        # Q&A is now available in its dedicated Ask Heron AI workspace.
    slots = {"findings": tabs["Findings & Exceptions"], "approval": tabs["Approval"]}
    with tabs["Field Review"]:
        render_interactive_pdf_viewer()
        render_field_review_and_workflow(slots)
    with tabs["Reconciliation"]:
        render_reconciliation_tab()
    with tabs["Findings & Exceptions"]:
        st.markdown('<div id="heron-nav-findings"></div>', unsafe_allow_html=True)
        render_structured_findings()
        render_manual_findings()
        render_report_followup_register()
    with tabs["Reports"]:
        st.markdown('<div id="heron-nav-reports"></div>', unsafe_allow_html=True)
        render_audit_downloads()
    with tabs["Overview"]:
        render_case_dashboard()
    with tabs["Audit Trail"]:
        render_audit_dashboard()
    with header_slot:
        render_case_header()

    st.divider()
    st.markdown(
        '<div class="heron-workspace-kicker">DOCUMENT ASSISTANT</div>',
        unsafe_allow_html=True,
    )
    st.markdown(
        '<div class="heron-workspace-title">Ask Heron AI</div>', unsafe_allow_html=True
    )
    st.caption("Search scanned loan documents and review source evidence.")
    with st.container(border=True):
        render_document_qa(prefix="page_bottom_")


# HERON_ENTERPRISE_NAVY_V2
APP_CSS += """
<style>
/* HERONIDP ENTERPRISE BANKING DESIGN */
:root {
  --heron-navy:#142B49;
  --heron-navy-deep:#10243D;
  --heron-blue:#315F91;
  --heron-blue-light:#EAF1F8;
  --heron-paper:#F3F6FA;
  --heron-line:#E1E7EF;
  --heron-muted:#64748B;
}

/* Application workspace */
html, body, [data-testid="stAppViewContainer"],
[data-testid="stMain"] {
  background:#F3F6FA !important;
  color:#1B2E45 !important;
}
.block-container {
  max-width:1540px !important;
  padding:1.5rem 2rem 3rem !important;
}

/* Strong navy enterprise sidebar */
[data-testid="stSidebar"],
[data-testid="stSidebar"] > div:first-child,
[data-testid="stSidebarContent"],
[data-testid="stSidebarUserContent"],
[data-testid="stSidebarHeader"] {
  background:#142B49 !important;
  color:#FFFFFF !important;
}
[data-testid="stSidebar"] {
  border-right:1px solid #29415E !important;
  box-shadow:3px 0 14px rgba(15,35,60,.12) !important;
}
[data-testid="stSidebar"] [data-testid="stMarkdownContainer"],
[data-testid="stSidebar"] [data-testid="stMarkdownContainer"] p,
[data-testid="stSidebar"] [data-testid="stCaptionContainer"],
[data-testid="stSidebar"] label,
[data-testid="stSidebar"] span {
  color:#D5E0ED !important;
}
[data-testid="stSidebar"] .heron-brand,
[data-testid="stSidebar"] .heron-brand span {
  color:#FFFFFF !important;
}
[data-testid="stSidebar"] .heron-mark {
  background:#FFFFFF !important;
  color:#142B49 !important;
  box-shadow:none !important;
}
[data-testid="stSidebar"] hr {
  border-color:#304966 !important;
}
[data-testid="stSidebar"] [data-testid="stVerticalBlock"] {
  gap:.35rem !important;
}
[data-testid="stSidebar"] .stButton button {
  background:transparent !important;
  color:#D5E0ED !important;
  border:1px solid transparent !important;
  border-radius:8px !important;
  text-align:left !important;
  min-height:2.45rem;
  transition:background .15s ease,border-color .15s ease;
}
[data-testid="stSidebar"] .stButton button:hover {
  background:#294665 !important;
  color:#FFFFFF !important;
  border-color:#3B5878 !important;
}
[data-testid="stSidebar"] [data-testid="stExpander"] {
  background:#1A3553 !important;
  border:1px solid #304966 !important;
  border-radius:11px !important;
}
[data-testid="stSidebar"] [data-testid="stExpander"] summary {
  color:#FFFFFF !important;
  background:transparent !important;
}
[data-testid="stSidebar"] [data-testid="stExpander"] details {
  background:#1A3553 !important;
  border-color:#304966 !important;
}
[data-testid="stSidebar"] [data-testid="stExpander"] .stButton button {
  background:transparent !important;
}
[data-testid="stSidebar"] [data-testid="stExpander"] .stButton button:hover {
  background:#294665 !important;
}

/* Main application header */
.heron-topbar {
  border-bottom:1px solid #DCE4ED !important;
  padding-bottom:1.1rem !important;
  margin-bottom:1.7rem !important;
}
.heron-topbar .heron-brand,
.heron-topbar .heron-nav-label {
  color:#142B49 !important;
}
.heron-topbar .heron-mark {
  background:#142B49 !important;
  color:#FFFFFF !important;
}
.heron-system { color:#64748B !important; }
.heron-hero h1 {
  color:#142B49 !important;
  font-size:2rem !important;
  font-weight:700 !important;
}

/* Workspace surfaces and cards */
.heron-card,
.heron-workspace-panel,
[data-testid="stMetric"],
[data-testid="stExpander"] {
  background:#FFFFFF !important;
  border:1px solid #E1E7EF !important;
  border-radius:12px !important;
  box-shadow:0 2px 8px rgba(20,43,73,.045) !important;
}
.heron-card-title,
.heron-workspace-title {
  color:#142B49 !important;
}
.heron-card-icon {
  background:#EAF1F8 !important;
  color:#315F91 !important;
}
.heron-section-title,
.heron-workspace-kicker {
  color:#315F91 !important;
}
.heron-task-chip {
  background:#EAF1F8 !important;
  color:#244D78 !important;
}

/* Metrics */
[data-testid="stMetricLabel"] {
  color:#64748B !important;
  font-weight:600 !important;
}
[data-testid="stMetricValue"] {
  color:#142B49 !important;
  font-weight:750 !important;
}

/* Tables and upload areas */
[data-testid="stDataFrame"],
[data-testid="stTable"] {
  border:1px solid #E1E7EF !important;
  border-radius:10px !important;
  overflow:hidden !important;
}
[data-testid="stFileUploader"] {
  background:#FFFFFF !important;
  border:1px solid #DCE4ED !important;
  border-radius:12px !important;
}
[data-testid="stFileUploader"] section {
  background:#F7F9FC !important;
  border:1px dashed #AEBFD2 !important;
  border-radius:10px !important;
}

/* Forms and controls */
[data-testid="stTextInput"] input,
[data-testid="stTextArea"] textarea,
[data-testid="stNumberInput"] input,
[data-baseweb="select"] > div {
  border:1px solid #CBD5E1 !important;
  border-radius:8px !important;
  background:#FFFFFF !important;
}
.stButton button[kind="primary"],
[data-testid="stFormSubmitButton"] button {
  background:#173D67 !important;
  color:#FFFFFF !important;
  border:1px solid #173D67 !important;
  border-radius:8px !important;
  font-weight:600 !important;
}
.stButton button[kind="primary"]:hover,
[data-testid="stFormSubmitButton"] button:hover {
  background:#244F7D !important;
  border-color:#244F7D !important;
}
[data-baseweb="tab-highlight"] {
  background:#315F91 !important;
}
[data-baseweb="tab"][aria-selected="true"] {
  color:#173D67 !important;
  font-weight:700 !important;
}
[data-testid="stAlert"] {
  border-radius:10px !important;
}
@media(max-width:900px) {
  .block-container {padding:1rem !important;}
}
@media(max-width:700px) {
  .block-container {padding:.75rem !important;}
}
</style>
"""


# HERONIDP_ENTERPRISE_DESIGN_SYSTEM
APP_CSS += """
<style>
:root {
  --heron-ink:#172B43;
  --heron-navy:#142B49;
  --heron-blue:#315F91;
  --heron-muted:#66788D;
  --heron-border:#DFE6EE;
  --heron-surface:#FFFFFF;
  --heron-canvas:#F4F7FB;
  --heron-soft:#EAF1F8;
}
html, body, [data-testid="stAppViewContainer"], [data-testid="stMain"] {
  background:var(--heron-canvas) !important;
  color:var(--heron-ink) !important;
  font-family:Inter,"Segoe UI",Arial,sans-serif !important;
}
.block-container {
  max-width:1500px !important;
  padding:1.35rem 2rem 3rem !important;
}
h1,h2,h3,h4 { color:var(--heron-navy) !important; letter-spacing:-.02em; }
h1 { font-weight:730 !important; }
p,label { line-height:1.5; }
[data-testid="stSidebar"], [data-testid="stSidebar"] > div:first-child,
[data-testid="stSidebarContent"], [data-testid="stSidebarUserContent"] {
  background:var(--heron-navy) !important;
  color:#fff !important;
}
[data-testid="stSidebar"] [data-testid="stMarkdownContainer"],
[data-testid="stSidebar"] [data-testid="stCaptionContainer"] {
  color:#DCE6F1 !important;
}
[data-testid="stSidebar"] .stButton button {
  border:1px solid transparent !important;
  border-radius:9px !important;
  color:#EAF1F8 !important;
  background:transparent !important;
  text-align:left !important;
  font-weight:560 !important;
  min-height:2.35rem !important;
}
[data-testid="stSidebar"] .stButton button:hover {
  background:#244465 !important;
  border-color:#3B5E80 !important;
}
[data-testid="stSidebar"] [data-testid="stExpander"] {
  background:#183552 !important;
  border:1px solid #294966 !important;
  border-radius:10px !important;
}
[data-testid="stSidebar"] [data-testid="stExpander"] summary {
  color:#fff !important;
  font-weight:650 !important;
}
[data-testid="stMetric"], [data-testid="stDataFrame"],
[data-testid="stTable"], [data-testid="stExpander"] {
  background:#fff !important;
  border:1px solid var(--heron-border) !important;
  border-radius:12px !important;
  box-shadow:0 2px 8px rgba(20,43,73,.035) !important;
}
[data-testid="stMetric"] { padding:1rem !important; }
[data-testid="stMetricLabel"] { color:var(--heron-muted) !important; font-weight:600 !important; }
[data-testid="stMetricValue"] { color:#173654 !important; font-weight:730 !important; }
.stButton button, .stDownloadButton button, [data-testid="stFormSubmitButton"] button {
  border-radius:9px !important;
  min-height:2.45rem;
  font-weight:620 !important;
}
.stButton button[kind="primary"], [data-testid="stFormSubmitButton"] button[kind="primary"] {
  background:#244F7D !important;
  border-color:#244F7D !important;
  color:#fff !important;
}
.stButton button[kind="primary"]:hover {
  background:#193D63 !important;
  border-color:#193D63 !important;
}
[data-testid="stTextInput"] input, [data-testid="stTextArea"] textarea,
[data-testid="stNumberInput"] input, [data-testid="stSelectbox"] [data-baseweb="select"] > div {
  border-radius:9px !important;
  border-color:#D5DFEA !important;
}
button[data-baseweb="tab"] { color:#61748A !important; font-weight:620 !important; }
button[data-baseweb="tab"][aria-selected="true"] {
  color:#1E4D7B !important; border-bottom-color:#315F91 !important;
}
[data-testid="stAlert"] { border-radius:10px !important; }
.heron-topbar { border-bottom:1px solid var(--heron-border) !important; }
.heron-workspace-panel,.heron-card { border-color:var(--heron-border) !important; }
@media(max-width:900px) {
  .block-container { padding:1rem !important; }
  .heron-workspace { grid-template-columns:1fr !important; }
}
</style>
"""


def main():
    import os as _os
    import sys as _sys

    _sys.path.insert(
        0, _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "Repo_Client")
    )
    from heron_ui import Screen
    from heron_ui import run as run_ui

    _setup_logging()
    config_errors = production_config_errors()
    if config_errors:
        st.error("Production configuration is incomplete: " + " ".join(config_errors))
        st.stop()
    st.markdown(APP_CSS + THEME_CSS, unsafe_allow_html=True)
    access_token, user = authenticate()
    user = user if isinstance(user, dict) else {}
    st.session_state["_heron_authenticated_user"] = user

    roles = []
    for key in ("roles", "role", "realm_access"):
        value = user.get(key)
        if isinstance(value, dict):
            value = value.get("roles", [])
        if isinstance(value, str):
            value = [value]
        if isinstance(value, (list, tuple, set)):
            roles.extend(str(v) for v in value)

    if DEV_MODE:
        roles.append("HERON_DEVELOPER")

    def developer_ui():
        check_hardware()
        header_col, signout_col = st.columns([8.5, 1.2], vertical_alignment="center")
        with header_col:
            st.markdown(
                '<div class="heron-topbar">'
                '<div class="heron-brand"><span class="heron-mark">H</span><span>HeronIDP</span></div>'
                '<div class="heron-nav-label">Loan Audit Workspace</div>'
                f'<div class="heron-system">{system_status_label()}</div></div>',
                unsafe_allow_html=True,
            )
        with signout_col:
            render_signout_button()
        render_navigation()
        render_pending_navigation_dialog()
        enforce_case_rules()
        st.markdown('<div id="home"></div>', unsafe_allow_html=True)
        scroll_to_pending_target()
        render_workspace_tabs()

    def audit_workspace():
        render_signout_button()
        render_pending_navigation_dialog()
        enforce_case_rules()
        scroll_to_pending_target()
        render_workspace_tabs()

    def overview_screen():
        from heron_ui.loan_files import figures
        from heron_ui.overview import render

        render(figures(globals()))

    def simple_files():
        from heron_ui.loan_files import render

        render(globals())

    run_ui(
        roles,
        developer_ui,
        [
            Screen("Workspace", "Dashboard", overview_screen),
            Screen("Workspace", "Loan Files", simple_files),
        ],
    )


main()


# HERONIDP_POLISHED_FINISH
APP_CSS += """
<style>
/* Refined enterprise finish: restrained contrast, consistent spacing and clear focus */
:root {
  --heron-ink:#172B43;
  --heron-muted:#66788D;
  --heron-border:#DFE6EE;
  --heron-surface:#FFFFFF;
  --heron-canvas:#F4F7FB;
  --heron-accent:#315F91;
  --heron-accent-soft:#EAF1F8;
}
html, body, [data-testid="stAppViewContainer"] {
  font-family: Inter, "Segoe UI", Arial, sans-serif !important;
  color:var(--heron-ink) !important;
}
.block-container { padding-top:1.35rem !important; }
h1, h2, h3, h4 { color:#142B49 !important; letter-spacing:-.018em; }
h1 { font-weight:720 !important; }
h2, h3 { font-weight:680 !important; }
p, label, [data-testid="stMarkdownContainer"] { line-height:1.52; }

/* Consistent controls */
.stButton button, .stDownloadButton button, [data-testid="stFormSubmitButton"] button {
  border-radius:9px !important;
  min-height:2.55rem;
  font-weight:650 !important;
  transition:background .15s ease, border-color .15s ease, box-shadow .15s ease;
}
.stButton button[kind="primary"], .stDownloadButton button[kind="primary"],
[data-testid="stFormSubmitButton"] button[kind="primary"] {
  background:#244F7D !important;
  border-color:#244F7D !important;
  color:#FFFFFF !important;
}
.stButton button[kind="primary"]:hover,
.stDownloadButton button[kind="primary"]:hover,
[data-testid="stFormSubmitButton"] button[kind="primary"]:hover {
  background:#193D63 !important;
  border-color:#193D63 !important;
  box-shadow:0 3px 10px rgba(25,61,99,.16);
}
.stButton button:focus-visible, input:focus-visible, textarea:focus-visible {
  outline:2px solid #6D9CCB !important;
  outline-offset:2px !important;
}
[data-testid="stTextInput"] input,
[data-testid="stTextArea"] textarea,
[data-testid="stNumberInput"] input,
[data-testid="stDateInput"] input,
[data-testid="stSelectbox"] [data-baseweb="select"] > div {
  border-radius:9px !important;
  border-color:#D5DFEA !important;
  background:#FFFFFF !important;
}
[data-testid="stTextInput"] input:focus,
[data-testid="stTextArea"] textarea:focus {
  border-color:#6D9CCB !important;
  box-shadow:0 0 0 2px rgba(109,156,203,.14) !important;
}

/* Tabs, cards, metrics and data surfaces */
button[data-baseweb="tab"] {
  color:#61748A !important;
  font-weight:620 !important;
  padding-top:.7rem !important;
  padding-bottom:.7rem !important;
}
button[data-baseweb="tab"][aria-selected="true"] {
  color:#1E4D7B !important;
  border-bottom-color:#315F91 !important;
}
[data-testid="stMetric"], [data-testid="stExpander"],
[data-testid="stDataFrame"], [data-testid="stTable"] {
  border:1px solid var(--heron-border) !important;
  border-radius:12px !important;
  box-shadow:0 2px 8px rgba(20,43,73,.035);
}
[data-testid="stMetric"] {
  background:#FFFFFF !important;
  padding:1rem 1.05rem !important;
}
[data-testid="stMetricLabel"] { color:#687B90 !important; font-weight:600; }
[data-testid="stMetricValue"] { color:#173654 !important; font-weight:720; }
[data-testid="stAlert"] { border-radius:10px !important; }
[data-testid="stFileUploader"] {
  box-shadow:0 4px 16px rgba(20,43,73,.045) !important;
}
.heron-workspace-panel, .heron-card {
  border-color:var(--heron-border) !important;
  box-shadow:0 3px 12px rgba(20,43,73,.035);
}
.heron-workspace-title { color:#173654 !important; }
.heron-workspace-help, .heron-card-desc { color:#687B90 !important; }

/* Cleaner dividers and restrained hover feedback */
hr { border-color:#E3E9F0 !important; }
[data-testid="stExpander"] summary:hover { color:#244F7D !important; }
a { color:#315F91; text-decoration-thickness:1px; text-underline-offset:2px; }

/* Keep the interface usable on smaller laptop screens */
@media (max-width: 900px) {
  .block-container { padding-left:1rem !important; padding-right:1rem !important; }
  .heron-workspace { grid-template-columns:1fr !important; }
  .heron-topbar { gap:.65rem; flex-wrap:wrap; }
  .heron-system { margin-left:0; width:100%; }
}
</style>
"""
