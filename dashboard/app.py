import sys
from pathlib import Path
from io import BytesIO
import base64
import hashlib
import secrets
import time
import requests
from urllib.parse import urlencode
import logging
import os
import re
import zipfile

logger = logging.getLogger(__name__)

import pandas as pd
import plotly.express as px
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.ui.theme import apply_theme
from src.ingestion.batch_validator import validate_loan_batch
from src.audit_engine.rule_engine import run_batch_audit



    

# Keycloak authorization-code + PKCE login
# Access token stays in Streamlit server-side session state.

AUTH_BASE = "http://localhost:8081/realms/heronidp/protocol/openid-connect"
API_BASE = "http://localhost:8001"
CLIENT_ID = st.secrets["auth"]["client_id"]
CLIENT_SECRET = st.secrets["auth"]["client_secret"]
REDIRECT_URI = "http://localhost:8503/"

# Server-side pending PKCE transactions (development: single process)
# Shared server-side store that survives Streamlit reruns
@st.cache_resource
def get_pending_pkce_store():
    return {}

pending = get_pending_pkce_store()

# Handle Keycloak callback
code = st.query_params.get("code")
state = st.query_params.get("state")

if code and state:
    transaction = pending.pop(state, None)

    # Remove OAuth parameters from the visible URL
    st.query_params.clear()

    if not transaction:
        st.error("OAuth state was not found. Please start login again.")
        st.stop()

    if time.time() - transaction["created"] > 600:
        st.error("Login expired. Please start login again.")
        st.stop()

    try:
        token_response = requests.post(
            f"{AUTH_BASE}/token",
            data={
                "grant_type": "authorization_code",
                "client_id": CLIENT_ID,
                "client_secret": CLIENT_SECRET,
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

        # Token remains server-side, not in the browser URL or UI.
        st.session_state["api_access_token"] = access_token

    except Exception:
        logger.exception("Login callback failed")
        st.error("Login expired or invalid. Please sign in again.")

# Start login if no access token is stored
if not st.session_state.get("api_access_token"):
    st.title("HeronIDP | Secure Staff Login")
    st.write("Sign in using your bank staff identity provider.")

    if st.button("Sign in with Keycloak", type="primary"):
        verifier = secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(
            hashlib.sha256(verifier.encode("ascii")).digest()
        ).rstrip(b"=").decode("ascii")
        state = secrets.token_urlsafe(32)

        # Remove expired pending login transactions
        # Remove expired transactions from the shared dictionary in place
        now = time.time()

        expired_states = [
            key for key, value in pending.items()
            if now - value["created"] >= 600
        ]

        for key in expired_states:
            pending.pop(key, None)

            # Save this login transaction in the shared store
        pending[state] = {
            "verifier": verifier,
            "created": now,
        }

        auth_url = f"{AUTH_BASE}/auth?" + urlencode({
            "client_id": CLIENT_ID,
            "response_type": "code",
            "scope": "openid profile email",
            "redirect_uri": REDIRECT_URI,
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        })

        st.markdown(f'<meta http-equiv="refresh" content="0;url={auth_url}">', unsafe_allow_html=True)
        st.stop()

    st.stop()

# Validate the user's access token through the protected API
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

except Exception:
    st.error("Could not authenticate with the HeronIDP API.")
    st.stop()


# Authenticated user details are intentionally hidden from the UI.

st.markdown('\n<style>\n:root { --heron-green:#303d22; --heron-olive:#68784a; --heron-ink:#22251f; --heron-muted:#777d72; --heron-paper:#f5f6f2; --heron-line:#e1e5dc; }\n.stApp { background:var(--heron-paper); color:var(--heron-ink); }\n[data-testid="stHeader"] { background:transparent; }\n.block-container { max-width:1180px; padding-top:1.25rem; padding-bottom:3rem; }\n.heron-topbar { display:flex; align-items:center; gap:1.6rem; margin:-1.25rem calc(50% - 50vw) 2rem; padding:.75rem max(2.5rem, calc((100vw - 1180px)/2)); min-height:58px; background:var(--heron-green); color:#f7f8f3; box-shadow:0 3px 14px rgba(25,32,18,.13); }\n.heron-brand { display:flex; align-items:center; gap:.55rem; font-weight:750; font-size:1.05rem; white-space:nowrap; }\n.heron-mark { display:inline-flex; width:34px; height:34px; align-items:center; justify-content:center; border-radius:9px; background:#e8eee1; color:var(--heron-green); font-weight:900; font-size:1.25rem; }\n.heron-nav { display:flex; align-items:center; gap:1.05rem; flex:1; font-size:.84rem; white-space:nowrap; }\n.heron-nav a { color:inherit; opacity:.88; text-decoration:none; padding:.55rem .7rem; border-radius:9px; transition:background .15s ease, opacity .15s ease; }\n.heron-nav a:hover { background:rgba(255,255,255,.13); opacity:1; }\n.heron-nav a.heron-active { background:#fff; color:#28321e; opacity:1; }\n.heron-system { display:flex; align-items:center; gap:.5rem; font-size:.76rem; white-space:nowrap; opacity:.92; }\n.heron-dot { width:8px; height:8px; border-radius:50%; background:#a9c98c; box-shadow:0 0 0 4px rgba(169,201,140,.15); }\n.heron-hero { padding:1rem 0 1.6rem; }\n.heron-eyebrow { color:#68784a; letter-spacing:.15em; font-weight:750; font-size:.75rem; margin-bottom:.55rem; }\n.heron-hero h1 { font-family:Georgia,\'Times New Roman\',serif; font-weight:400; letter-spacing:-.035em; font-size:clamp(2.8rem,4.5vw,4.3rem); line-height:1.04; color:#24271f; margin:0 0 .75rem; }\n.heron-hero p { color:#74786e; font-size:1rem; margin:0; max-width:760px; }\nh2, h3 { color:#272b22; letter-spacing:-.02em; }\nh3 { font-size:1.25rem !important; margin-top:1.2rem !important; }\ndiv[data-testid="stFileUploader"] { border:1px solid var(--heron-line); border-radius:13px; background:#fff; padding:.65rem; }\ndiv[data-testid="stTextInput"] input, div[data-testid="stSelectbox"] div[data-baseweb="select"] { border-radius:9px; background:#fff; border-color:#d9ded2; }\n.stButton button, .stDownloadButton button { border-radius:9px; border:1px solid #d8dfd0; padding:.58rem 1rem; font-weight:650; }\n.stButton button[kind="primary"] { background:var(--heron-green); border-color:var(--heron-green); }\ndiv[data-testid="stDataFrame"] { border:1px solid var(--heron-line); border-radius:12px; overflow:hidden; background:#fff; }\ndiv[data-testid="stAlert"] { border-radius:10px; }\nsection[data-testid="stSidebar"] { display:none !important; }\n[data-testid="collapsedControl"] { display:none !important; }\n[data-testid="stAppViewContainer"] > .main { margin-left:0 !important; }\n@media (max-width: 1050px) { .heron-topbar { gap:.9rem; padding-left:1.2rem; padding-right:1.2rem; } .heron-nav { gap:.6rem; overflow:hidden; } .heron-system { display:none; } }\n@media (max-width: 700px) { .heron-nav { display:none; } .heron-topbar { margin-bottom:1rem; } .heron-hero h1 { font-size:2.6rem; } }\n</style>\n', unsafe_allow_html=True)

st.markdown(
    """
    <div class="heron-topbar">
      <div class="heron-brand"><span class="heron-mark">H</span><span>HeronIDP</span></div>
      <nav class="heron-nav" aria-label="Main navigation">
        <a href="#home">Home</a>
        <a class="heron-active" href="#document-processing">Document Processing</a>
        <a href="#ingest">Ingest</a>
        <a href="#process">Process</a>
        <a href="#reports">Reports &amp; Search</a>
        <a href="#monitor">Monitor</a>
        <a href="#setup">Setup</a>
      </nav>
      <div class="heron-system"><span class="heron-dot"></span> All systems operational</div>
    </div>
    <div id="home" class="heron-hero">
      <div class="heron-eyebrow">LOAN AUDIT REVIEW</div>
      <h1>Documents, findings<br/>and evidence</h1>
      <p>Review uploaded loan documents, extracted information and audit exceptions in one workspace.</p>
    </div>
    """,
    unsafe_allow_html=True,
)

st.markdown('<div id="document-processing"></div><div id="ingest"></div>', unsafe_allow_html=True)
st.markdown("### Document intake", unsafe_allow_html=False)

zip_loan_id = st.text_input(
    "Existing loan ID",
    key="zip_document_loan_id",
)

zip_file = st.file_uploader(
    "Choose a ZIP containing loan documents",
    type=["zip"],
    key="loan_documents_zip",
)

if st.button(
    "Upload ZIP to quarantine",
    key="upload_loan_documents_zip",
    disabled=not zip_loan_id.strip() or zip_file is None,
):
    try:
        response = requests.post(
            f"{API_BASE}/api/v1/loans/{zip_loan_id.strip()}/documents",
            headers={
                "Authorization": f"Bearer {access_token}",
            },
            files={
                "file": (
                    zip_file.name,
                    zip_file.getvalue(),
                    "application/zip",
                ),
            },
            timeout=120,
        )

        if response.status_code == 201:
            result = response.json()
            st.success("Documents uploaded securely.")
        else:
            st.error(
                f"Upload failed ({response.status_code}): "
                f"{response.text}"
            )

    except requests.RequestException as exc:
        st.error(f"Could not connect to document upload API: {exc}")



# ---------------------------------------------------------------------------
# Document scanning from the selected ZIP
# ---------------------------------------------------------------------------
# This scanner keeps the ZIP in memory (no archive extraction to disk).
# OCR/text extraction and keyword classification are performed per document.
# YOLO is optional and requires a trained model path in YOLO_MODEL_PATH.
import re
from collections import Counter

MAX_ZIP_BYTES = 100 * 1024 * 1024
MAX_UNPACKED_BYTES = 500 * 1024 * 1024
MAX_ZIP_FILES = 200
SUPPORTED_DOCUMENTS = {
    ".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp",
    ".docx", ".txt"
}

DOCUMENT_KEYWORDS = {
    "KYC / Identity": [
        "kyc", "identity proof", "pan card", "aadhaar", "passport",
        "voter id", "driving licence", "driving license"
    ],
    "Loan Application": [
        "loan application", "application form", "loan applicant", "borrower"
    ],
    "Income / Salary Proof": [
        "salary slip", "payslip", "form 16", "income proof",
        "income tax return", "itr"
    ],
    "Bank Statement": [
        "bank statement", "account statement", "transaction history",
        "opening balance", "closing balance"
    ],
    "Sanction Letter": [
        "sanction letter", "loan sanctioned", "sanctioned amount",
        "terms and conditions of sanction"
    ],
    "Property / Collateral": [
        "sale deed", "title deed", "property valuation",
        "encumbrance certificate", "collateral", "property document"
    ],
    "Credit Report": ["credit report", "cibil", "credit score"],
    "Legal / Agreement": [
        "loan agreement", "loan agrement", "mortgage deed",
        "legal opinion", "title search"
    ],
}

def classify_document_text(text):
    text_lower = (text or "").lower()
    scores = {
        label: sum(1 for keyword in keywords if keyword in text_lower)
        for label, keywords in DOCUMENT_KEYWORDS.items()
    }
    if not text_lower.strip() or not max(scores.values(), default=0):
        return "Unknown / review", 0.0
    label, matches = max(scores.items(), key=lambda item: item[1])
    # This is a keyword-match score, not an ML probability.
    confidence = min(0.95, 0.45 + 0.15 * matches)
    return label, round(confidence, 2)

def classify_sensitive_data(text):
    text = text or ""
    findings = []
    if re.search(r"\b\d{4}\s?\d{4}\s?\d{4}\b", text):
        findings.append("Aadhaar-like 12-digit pattern")
    if re.search(r"\b[A-Z]{5}\d{4}[A-Z]\b", text, re.I):
        findings.append("PAN-like pattern")
    if re.search(r"\b(?:account|a/c)\s*(?:no\.?|number)?\s*[:\-]?\s*\d{8,18}\b", text, re.I):
        findings.append("Bank account-like pattern")
    if re.search(r"\b(?:mobile|phone|contact)\s*(?:no\.?)?\s*[:\-]?\s*(?:\+91[- ]?)?[6-9]\d{9}\b", text, re.I):
        findings.append("Indian mobile-like pattern")
    if findings:
        return "Sensitive: " + "; ".join(findings)
    if re.search(r"\b(?:loan account|borrower|salary|bank statement|customer id)\b", text, re.I):
        return "Confidential financial"
    return "Unclassified - review"

def extract_document_text(filename, content):
    extension = Path(filename).suffix.lower()

    if extension == ".txt":
        return content.decode("utf-8", errors="replace"), "Text file"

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
            import pytesseract
            from PIL import Image
            pytesseract.pytesseract.tesseract_cmd = os.environ.get(
                "TESSERACT_CMD",
                r"C:\Program Files\Tesseract-OCR\tesseract.exe"
            )
            pdf = fitz.open(stream=content, filetype="pdf")
            if len(pdf) > 100:
                return "", "PDF over 100-page scan limit"
            output = []
            for page in pdf:
                text = page.get_text("text") or ""
                if len(text.strip()) < 30:
                    try:
                        pix = page.get_pixmap(matrix=fitz.Matrix(1.5, 1.5), alpha=False)
                        image = Image.open(BytesIO(pix.tobytes("png"))).convert("RGB")
                        text = pytesseract.image_to_string(image)
                    except Exception:
                        # Native PDF text still remains available if OCR is absent.
                        pass
                output.append(text)
            return "\n".join(output), "PDF text extraction + OCR fallback"
        except Exception as exc:
            # Fallback for text-based PDFs if PyMuPDF isn't installed.
            try:
                from pypdf import PdfReader
                reader = PdfReader(BytesIO(content))
                if len(reader.pages) > 100:
                    return "", "PDF over 100-page scan limit"
                return "\n".join(page.extract_text() or "" for page in reader.pages), "PDF text (OCR not configured)"
            except Exception:
                return "", f"PDF reader unavailable: {exc}"

    if extension in {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp"}:
        try:
            import pytesseract
            from PIL import Image
            pytesseract.pytesseract.tesseract_cmd = os.environ.get(
                "TESSERACT_CMD",
                r"C:\Program Files\Tesseract-OCR\tesseract.exe"
            )
            image = Image.open(BytesIO(content)).convert("RGB")
            return pytesseract.image_to_string(image), "Image OCR"
        except Exception as exc:
            return "", f"Image OCR unavailable: {exc}"

    return "", "Unsupported file type"

def run_yolo_detection(filename, content):
    model_path = os.environ.get("YOLO_MODEL_PATH", "").strip()
    if not model_path:
        return "Not configured - set YOLO_MODEL_PATH to trained weights"
    extension = Path(filename).suffix.lower()
    try:
        from ultralytics import YOLO
        import tempfile
        if extension == ".pdf":
            import fitz
            pdf = fitz.open(stream=content, filetype="pdf")
            if not len(pdf):
                return "No pages"
            pix = pdf[0].get_pixmap(matrix=fitz.Matrix(1.5, 1.5), alpha=False)
            image_bytes = pix.tobytes("png")
            suffix = ".png"
        elif extension in {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp"}:
            image_bytes = content
            suffix = extension
        else:
            return "Not applicable"
        with tempfile.NamedTemporaryFile(suffix=suffix) as temp_file:
            temp_file.write(image_bytes)
            temp_file.flush()
            model = YOLO(model_path)
            result = model.predict(temp_file.name, conf=0.25, verbose=False)[0]
            names = result.names
            labels = []
            if result.boxes is not None:
                for box in result.boxes:
                    class_id = int(box.cls.item())
                    confidence = float(box.conf.item())
                    labels.append(f"{names.get(class_id, class_id)} ({confidence:.2f})")
            return "; ".join(labels) if labels else "No configured object detected"
    except Exception as exc:
        return f"YOLO unavailable/error: {exc}"

def scan_uploaded_zip(zip_bytes):
    if len(zip_bytes) > MAX_ZIP_BYTES:
        raise ValueError("ZIP is larger than the 100 MB scan limit.")
    results = []
    total_unpacked = 0

    with zipfile.ZipFile(BytesIO(zip_bytes)) as archive:
        entries = [entry for entry in archive.infolist() if not entry.is_dir()]
        if len(entries) > MAX_ZIP_FILES:
            raise ValueError(f"ZIP contains more than {MAX_ZIP_FILES} files.")

        for entry in entries:
            archive_path = Path(entry.filename)
            if (archive_path.is_absolute() or ".." in archive_path.parts
                    or entry.filename.startswith(("/", "\\"))):
                results.append({
                    "Document": entry.filename,
                    "Scan status": "Rejected unsafe archive path"
                })
                continue
            # ZIP symlink entries are not followed or written to disk.
            if ((entry.external_attr >> 16) & 0o170000) == 0o120000:
                results.append({
                    "Document": entry.filename,
                    "Scan status": "Rejected symbolic link"
                })
                continue

            total_unpacked += entry.file_size
            if total_unpacked > MAX_UNPACKED_BYTES:
                raise ValueError("ZIP expands beyond the 500 MB scan limit.")

            if archive_path.suffix.lower() not in SUPPORTED_DOCUMENTS:
                results.append({
                    "Document": entry.filename,
                    "Scan status": "Skipped unsupported file",
                    "Document type": "Not scanned",
                    "Data classification": "Not scanned",
                    "OCR status": "Unsupported file type",
                    "YOLO results": "Not applicable",
                    "OCR character count": 0,
                })
                continue

            try:
                content = archive.read(entry)
                text, ocr_status = extract_document_text(entry.filename, content)
                doc_type, confidence = classify_document_text(text)
                results.append({
                    "Document": entry.filename,
                    "Scan status": "Scanned" if text.strip() else "Needs review",
                    "Document type": doc_type,
                    "Keyword score": confidence,
                    "Data classification": classify_sensitive_data(text),
                    "OCR status": ocr_status,
                    "OCR character count": len(text),
                    "YOLO results": run_yolo_detection(entry.filename, content),
                    "Extracted text preview": re.sub(r"\s+", " ", text)[:1000],
                })
            except Exception as exc:
                results.append({
                    "Document": entry.filename,
                    "Scan status": f"Scan error: {exc}"
                })

    report = pd.DataFrame(results)
    return report

st.markdown('<div id="process"></div>', unsafe_allow_html=True)
st.markdown("### Document scan", unsafe_allow_html=False)
if st.button(
    "Scan ZIP with OCR and classification",
    key="scan_documents_zip",
    disabled=zip_file is None,
    type="primary",
):
    try:
        with st.spinner("Checking ZIP and scanning documents..."):
            scan_report = scan_uploaded_zip(zip_file.getvalue())
        st.session_state["document_scan_report"] = scan_report
        st.session_state["document_scan_zip_name"] = zip_file.name
        st.success("Document scan finished.")
    except Exception as exc:
        st.error(f"Document scan failed: {exc}")

if "document_scan_report" in st.session_state:
    scan_report = st.session_state["document_scan_report"]
    st.write(f"Scan report: {st.session_state.get('document_scan_zip_name', 'ZIP')}")
    st.dataframe(scan_report, use_container_width=True, hide_index=True)
    st.download_button(
        "Download document scan report (CSV)",
        scan_report.to_csv(index=False).encode("utf-8"),
        "document_scan_report.csv",
        "text/csv",
        key="download_document_scan_report",
    )


st.markdown('<div id="setup"></div>', unsafe_allow_html=True)

# Loan master is read only from the ZIP selected above.
source_df = None
if zip_file is None:
    st.info("Upload a ZIP containing loan documents and one loan-master CSV or Excel file.")
    st.stop()

try:
    with zipfile.ZipFile(BytesIO(zip_file.getvalue())) as archive:
        candidates = [
            item for item in archive.infolist()
            if not item.is_dir()
            and item.filename.lower().endswith((".csv", ".xlsx", ".xls"))
            and not Path(item.filename).name.startswith("~$")
        ]
        if not candidates:
            st.stop()

        if len(candidates) > 1:
            chosen_master = st.selectbox(
                "Select the loan-master file inside the ZIP",
                options=[item.filename for item in candidates],
                key="zip_master_choice",
            )
        else:
            chosen_master = candidates[0].filename

        master_bytes = archive.read(chosen_master)
        if chosen_master.lower().endswith(".csv"):
            source_df = pd.read_csv(BytesIO(master_bytes))
        else:
            source_df = pd.read_excel(BytesIO(master_bytes))

except Exception as exc:
    st.error(f"Could not read the loan-master file from ZIP: {exc}")
    st.stop()


st.subheader("Portfolio overview")
st.markdown('<div id="reports"></div>', unsafe_allow_html=True)
st.subheader("Audit intelligence")
st.subheader("Loan exceptions")
st.metric("Uploaded loans", len(source_df))

valid_df, errors_df, summary = validate_loan_batch(source_df)

c1, c2, c3 = st.columns(3)
c1.metric("Valid loans", summary["valid_rows"])
c2.metric("Invalid loans", summary["invalid_rows"])
c3.metric("Validation errors", summary["total_errors"])

if summary["missing_columns"]:
    st.error("Missing columns: " + ", ".join(summary["missing_columns"]))
    st.stop()

if not errors_df.empty:
    st.warning("Invalid records require correction.")
    st.dataframe(errors_df, use_container_width=True)

    st.download_button(
        "Download validation errors",
        errors_df.to_csv(index=False).encode("utf-8"),
        "validation_errors.csv",
        "text/csv"
    )
else:
    st.success("All uploaded records passed structural validation.")

if valid_df.empty:
    st.error("No valid records available for audit.")
    st.stop()

if st.button("Run automated audit", type="primary"):
    try:
        findings = run_batch_audit(valid_df.copy())

        Path("reports").mkdir(exist_ok=True)
        findings.to_csv("reports/audit_findings.csv", index=False)

        st.session_state["audit_findings"] = findings
        st.session_state["audit_loans"] = valid_df.copy()

        st.success("Audit completed successfully.")
    except Exception as exc:
        st.error(f"Audit failed: {exc}")
        st.stop()

if "audit_findings" not in st.session_state:
    st.info("Click Run automated audit to view findings.")
    st.stop()

findings = st.session_state["audit_findings"].copy()

st.divider()
st.subheader("Audit performance")

critical = 0
high = 0
medium = 0

if not findings.empty and "severity" in findings.columns:
    severity = findings["severity"].astype(str).str.upper()
    critical = int((severity == "CRITICAL").sum())
    high = int((severity == "HIGH").sum())
    medium = int((severity == "MEDIUM").sum())

a, b, c, d = st.columns(4)
a.metric("Loans audited", len(st.session_state["audit_loans"]))
b.metric("Total findings", len(findings))
c.metric("Critical findings", critical)
d.metric("High findings", high)

if findings.empty:
    st.success("No findings generated.")
else:
    if "severity" in findings.columns:
        severity_chart = (
            findings["severity"].fillna("Unknown")
            .value_counts()
            .rename_axis("Severity")
            .reset_index(name="Count")
        )

        st.plotly_chart(
            px.pie(
                severity_chart,
                names="Severity",
                values="Count",
                title="Findings by severity",
                hole=0.45
            ),
            use_container_width=True
        )

    if "category" in findings.columns:
        category_chart = (
            findings["category"].fillna("Unknown")
            .value_counts()
            .rename_axis("Category")
            .reset_index(name="Count")
        )

        st.plotly_chart(
            px.bar(
                category_chart,
                x="Category",
                y="Count",
                title="Findings by category"
            ),
            use_container_width=True
        )

    st.subheader("Detailed audit findings")
    st.dataframe(findings, use_container_width=True)

    st.download_button(
        "Download audit findings CSV",
        findings.to_csv(index=False).encode("utf-8"),
        "audit_findings.csv",
        "text/csv"
    )

    excel_buffer = BytesIO()

    with pd.ExcelWriter(excel_buffer, engine="openpyxl") as writer:
        st.session_state["audit_loans"].to_excel(
            writer, sheet_name="Audited Loans", index=False
        )
        findings.to_excel(
            writer, sheet_name="Audit Findings", index=False
        )
        errors_df.to_excel(
            writer, sheet_name="Validation Errors", index=False
        )

    st.download_button(
        "Download Excel audit workbook",
        excel_buffer.getvalue(),
        "home_loan_audit_report.xlsx",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )

st.caption(
    "Prototype only. Audit thresholds require approval against applicable "
    "bank policies. Automated exceptions require auditor review."
)
