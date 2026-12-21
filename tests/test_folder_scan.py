"""Local Folder Audit: policy, discovery, resumable jobs, classification and reports."""
import os
import zipfile
from io import BytesIO
from pathlib import Path

import pandas as pd
import pytest

from src.folder_scan import runner
from src.folder_scan.discovery import discover
from src.folder_scan.jobs import JobStore
from src.folder_scan.policy import PolicyError, parse_roots, validate_folder
from src.folder_scan.reports import classify, summarise, to_csv, to_pdf, to_xlsx
from src.folder_scan.runner import plan_batches, run_batches

SUPPORTED = {".pdf", ".txt", ".docx", ".xlsx", ".csv", ".png"}


def fake_scanner(zip_bytes, details, pdf_files, progress_callback=None):
    """Mirrors scan_uploaded_zip's result columns without OCR."""
    rows = []
    with zipfile.ZipFile(BytesIO(zip_bytes)) as z:
        for name in z.namelist():
            data = z.read(name)
            if b"CORRUPT" in data:
                rows.append({"Document": name, "Scan status": "Scan error: PdfReadError: secret text",
                             "Document type": "Unknown", "OCR status": "Failed", "OCR character count": 0})
            elif not data.strip():
                rows.append({"Document": name, "Scan status": "Scanned", "Document type": "Unclassified",
                             "OCR status": "No text", "OCR character count": 0})
            else:
                rows.append({"Document": name, "Scan status": "Scanned", "Document type": "Sanction Letter",
                             "OCR status": "PDF text", "OCR character count": len(data),
                             "Extracted text preview": "SHOULD NOT APPEAR IN REPORTS"})
    if progress_callback:
        progress_callback("scanning")
    return pd.DataFrame(rows)


@pytest.fixture
def tmp_path():
    """Pytest's default temp folder sits under C:\\Windows and is correctly refused by the policy,
    so these tests use a scratch folder in the user profile instead."""
    import shutil
    import uuid
    base = Path.home() / ".heron_scan_tests" / uuid.uuid4().hex
    base.mkdir(parents=True)
    yield base
    shutil.rmtree(base, ignore_errors=True)


@pytest.fixture
def tree(tmp_path):
    root = tmp_path / "permitted"
    (root / "sub" / "deeper").mkdir(parents=True)
    (root / "a.pdf").write_bytes(b"%PDF-1.4 real content for a")
    (root / "sub" / "b.txt").write_bytes(b"plain text document")
    (root / "sub" / "deeper" / "dup_of_a.pdf").write_bytes(b"%PDF-1.4 real content for a")   # duplicate
    (root / "notes.exe").write_bytes(b"MZ unsupported")
    (root / "empty.pdf").write_bytes(b"")
    (root / "bad.pdf").write_bytes(b"CORRUPT pdf")
    (root / "sub" / "c.docx").write_bytes(b"docx-ish bytes")
    return root, tmp_path


# ---- policy ------------------------------------------------------------
def test_no_roots_configured_refuses(tree):
    root, tmp = tree
    with pytest.raises(PolicyError, match="No scan folders"):
        validate_folder(str(root), [], tmp / "app")


def test_folder_outside_roots_refused(tree):
    root, tmp = tree
    other = tmp / "elsewhere"
    other.mkdir()
    with pytest.raises(PolicyError, match="outside"):
        validate_folder(str(other), [root.resolve()], tmp / "app")


def test_permitted_folder_accepted_and_application_folder_refused(tree):
    root, tmp = tree
    assert validate_folder(str(root), [root.resolve()], tmp / "app") == root.resolve()
    app = tmp / "app"
    (app / "src").mkdir(parents=True)
    with pytest.raises(PolicyError, match="application"):
        validate_folder(str(app), [tmp.resolve()], app)


def test_system_folder_refused_by_location(tmp_path):
    bad = Path(os.environ.get("SystemRoot", "C:/Windows")) / "System32"
    with pytest.raises(PolicyError, match="System|outside"):
        validate_folder(str(bad), [Path(os.environ.get("SystemRoot", "C:/Windows")).parent.resolve()], tmp_path / "app")


def test_system_folder_name_refused(tmp_path):
    bad = tmp_path / "Recycle" / "$Recycle.Bin"
    bad.mkdir(parents=True)
    with pytest.raises(PolicyError, match="System"):
        validate_folder(str(bad), [tmp_path.resolve()], tmp_path / "app")


def test_symlink_selection_refused(tree):
    root, tmp = tree
    link = tmp / "link_to_root"
    try:
        os.symlink(root, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlink creation not permitted on this machine")
    with pytest.raises(PolicyError, match="link"):
        validate_folder(str(link), [tmp.resolve()], tmp / "app")


def test_parse_roots_splits_and_ignores_empty(tmp_path):
    roots = parse_roots(f"{tmp_path};;  ")
    assert roots == [tmp_path.resolve()]


# ---- discovery ---------------------------------------------------------
def test_discovery_classifies_and_detects_duplicates(tree):
    root, _ = tree
    records, s = discover(root, supported_extensions=SUPPORTED, recursive=True)
    by = {r.relative_path: r for r in records}
    assert by["notes.exe"].discovery_status == "Unsupported"
    assert by["empty.pdf"].discovery_status == "Empty"
    dup = by["sub/deeper/dup_of_a.pdf"]
    assert dup.duplicate_of == "a.pdf" and dup.scan_status == "NOT_SCANNED"
    assert by["a.pdf"].scan_status == "PENDING" and by["a.pdf"].sha256
    assert s["duplicates"] == 1 and s["unsupported"] == 1 and s["empty"] == 1


def test_non_recursive_skips_subfolders(tree):
    root, _ = tree
    records, _ = discover(root, supported_extensions=SUPPORTED, recursive=False)
    assert all("/" not in r.relative_path for r in records)


def test_discovery_does_not_modify_sources(tree):
    root, _ = tree
    before = {p: (p.stat().st_size, p.stat().st_mtime_ns) for p in root.rglob("*") if p.is_file()}
    discover(root, supported_extensions=SUPPORTED)
    after = {p: (p.stat().st_size, p.stat().st_mtime_ns) for p in root.rglob("*") if p.is_file()}
    assert before == after


# ---- jobs, batches and resume -------------------------------------------
def make_job(store, root):
    records, summary = discover(root, supported_extensions=SUPPORTED)
    return store.create(folder=str(root), recursive=True, requested_by="tester", records=records, summary=summary)


def test_full_run_classifies_each_file(tree, tmp_path):
    root, _ = tree
    store = JobStore(tmp_path / "jobs")
    job = make_job(store, root)
    run_batches(store, job, source_root=root, scanner=fake_scanner)
    assert job["status"] == "COMPLETED"
    by = {f["relative_path"]: f for f in job["files"]}
    assert by["a.pdf"]["scan_status"] == "SCANNED" and by["a.pdf"]["text_characters"] > 0
    assert by["bad.pdf"]["scan_status"] == "FAILED" and by["bad.pdf"]["error_code"] == "SCANNER_ERROR"
    assert by["sub/deeper/dup_of_a.pdf"]["scan_status"] == "NOT_SCANNED"        # never sent to scanner


def test_scanner_exception_is_recorded_without_its_text(tree, tmp_path):
    root, _ = tree
    store = JobStore(tmp_path / "jobs")
    job = make_job(store, root)

    def boom(*a, **k):
        raise RuntimeError("patient name Pradeep Kumar")
    run_batches(store, job, source_root=root, scanner=boom)
    assert job["status"] == "COMPLETED"
    assert all(f["error_code"] in ("BATCH_ERROR", "") for f in job["files"] if f["scan_status"] == "FAILED")
    assert "Pradeep" not in (tmp_path / "jobs" / f"{job['job_id']}.json").read_text()


def test_interrupted_job_resumes_without_reprocessing(tree, tmp_path, monkeypatch):
    root, _ = tree
    store = JobStore(tmp_path / "jobs")
    job = make_job(store, root)
    monkeypatch.setattr(runner, "MAX_BATCH_FILES", 2)
    run_batches(store, job, source_root=root, scanner=fake_scanner, max_batches=1)
    assert job["status"] == "INTERRUPTED"
    done_first = [f["file_id"] for f in job["files"] if f["scan_status"] in ("SCANNED", "FAILED")]
    reloaded = store.load(job["job_id"])
    calls = []

    def counting(zip_bytes, *a, **k):
        import zipfile as zf
        calls.append(set(zf.ZipFile(BytesIO(zip_bytes)).namelist()))
        return fake_scanner(zip_bytes, *a, **k)
    run_batches(store, reloaded, source_root=root, scanner=counting)
    assert reloaded["status"] == "COMPLETED"
    scanned_again = set().union(*calls)
    assert not any(fid in " ".join(scanned_again) for fid in done_first)


def test_retry_failed_requeues_and_completes(tree, tmp_path):
    root, _ = tree
    store = JobStore(tmp_path / "jobs")
    job = make_job(store, root)
    run_batches(store, job, source_root=root, scanner=fake_scanner)
    assert JobStore.requeue_failed(job) >= 1
    run_batches(store, job, source_root=root, scanner=fake_scanner)
    assert job["status"] == "COMPLETED"


def test_batches_respect_count_and_size_limits():
    files = [{"size_bytes": 30 * 1024 * 1024, "f": i} for i in range(5)]
    batches = plan_batches(files)
    assert all(sum(f["size_bytes"] for f in b) <= runner.MAX_BATCH_BYTES or len(b) == 1 for b in batches)
    assert sum(len(b) for b in batches) == 5
    many = [{"size_bytes": 1} for _ in range(100)]
    assert max(len(b) for b in plan_batches(many)) <= runner.MAX_BATCH_FILES


def test_job_ids_are_validated(tmp_path):
    store = JobStore(tmp_path)
    with pytest.raises(ValueError):
        store.load("../../etc/passwd")


# ---- classification and reports -----------------------------------------
def test_audit_classification_separates_technical_from_findings(tree, tmp_path):
    root, _ = tree
    store = JobStore(tmp_path / "jobs")
    job = make_job(store, root)
    run_batches(store, job, source_root=root, scanner=fake_scanner)
    rows = {r["Relative Path"]: r for r in (classify(f) for f in job["files"])}
    assert rows["empty.pdf"]["Audit Status"] == "Failed" and rows["empty.pdf"]["Finding Category"] == "Document finding: empty"
    assert rows["notes.exe"]["Finding Category"] == "Document finding: unsupported format"
    assert rows["sub/deeper/dup_of_a.pdf"]["Duplicate Status"] == "Duplicate"
    assert rows["bad.pdf"]["Finding Category"] == "Technical failure"
    assert rows["a.pdf"]["Audit Status"] == "Passed"


def test_summary_counts(tree, tmp_path):
    root, _ = tree
    store = JobStore(tmp_path / "jobs")
    job = make_job(store, root)
    run_batches(store, job, source_root=root, scanner=fake_scanner)
    stats, _ = summarise(job)
    assert stats["files_discovered"] == 7 and stats["duplicates"] == 1 and stats["unsupported"] == 1


def test_reports_generate_and_exclude_extracted_text(tree, tmp_path):
    root, _ = tree
    store = JobStore(tmp_path / "jobs")
    job = make_job(store, root)
    run_batches(store, job, source_root=root, scanner=fake_scanner)
    csv_bytes = to_csv(job)
    xlsx_bytes = to_xlsx(job)
    pdf_bytes = to_pdf(job)
    assert csv_bytes.startswith(b"\xef\xbb\xbf# Report") and job["job_id"].encode() in csv_bytes
    assert xlsx_bytes[:2] == b"PK" and pdf_bytes[:5] == b"%PDF-"
    for blob in (csv_bytes, xlsx_bytes, pdf_bytes):
        assert b"SHOULD NOT APPEAR" not in blob


def test_csv_neutralises_formulas(tmp_path):
    job = {"job_id": "a" * 24, "created": "", "updated": "", "folder": "=cmd", "recursive": False,
           "requested_by": "u", "status": "COMPLETED",
           "summary": {"files_found": 1, "supported": 0, "unsupported": 0, "unreadable": 0, "empty": 0,
                       "duplicates": 0, "to_scan": 0, "unreadable_folders": 0},
           "files": [{"file_id": "F1", "relative_path": "=evil.pdf", "name": "=evil.pdf", "extension": ".pdf",
                      "size_bytes": 0, "modified": "", "sha256": "", "discovery_status": "Empty",
                      "duplicate_of": "", "scan_status": "NOT_SCANNED", "error_code": "", "ocr_status": "",
                      "document_type": "", "text_characters": 0}]}
    text = to_csv(job).decode("utf-8-sig")
    assert "'=evil.pdf" in text and "'=cmd" in text


def test_scanner_review_statuses_are_not_mislabelled():
    from src.folder_scan.runner import _apply_result
    rec = {"scan_status": "", "error_code": ""}
    _apply_result(rec, {"Scan status": "Needs review - OCR engine fallback; source scan is about 85 DPI",
                        "OCR status": "x", "Document type": float("nan"), "OCR character count": 10})
    assert rec["scan_status"] == "SCANNED" and rec["error_code"] == "LOW_RESOLUTION"
    assert rec["document_type"] == ""
    rec2 = {"scan_status": "", "error_code": ""}
    _apply_result(rec2, {"Scan status": "Needs review - OCR engine fallback; verify text"})
    assert rec2["error_code"] == "OCR_NEEDS_REVIEW"
    rec3 = {"scan_status": "", "error_code": ""}
    _apply_result(rec3, {"Scan status": "Needs review - encrypted or password-protected PDF; not processed"})
    assert rec3["error_code"] == "ENCRYPTED_PDF"
    rec4 = {"scan_status": "", "error_code": ""}
    _apply_result(rec4, {"Scan status": "Scan error: boom secret"})
    assert rec4["scan_status"] == "FAILED" and rec4["error_code"] == "SCANNER_ERROR"
