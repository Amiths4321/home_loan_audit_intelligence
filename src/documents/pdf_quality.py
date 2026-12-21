"""PDF integrity, readability and structure assessment (read-only on the document bytes).

Nothing here modifies or discards the original PDF. The result records the
document SHA-256 and page-level evidence so a reviewer can see *why* a document
was judged readable, scanned, damaged or incomplete. Unreadable or damaged
evidence is reported as such - it is never treated as verified.
"""
from __future__ import annotations

import hashlib
import io
import re
import warnings
from dataclasses import dataclass, field

MAX_PAGES = 500
MAX_BYTES = 50 * 1024 * 1024
_PAGE_OF = re.compile(r"(?i)\bpage\s+(\d{1,4})\s+of\s+(\d{1,4})\b")
_WORD = re.compile(r"[A-Za-z0-9]{2,}")


@dataclass(frozen=True)
class PageAssessment:
    number: int
    chars: int
    words: int
    readability: float          # 0..1 share of plausible words in the text layer
    has_images: bool
    kind: str                   # TEXT | NEEDS_OCR | BLANK | UNREADABLE
    declared_page: int | None   # "Page X of Y" -> X
    declared_total: int | None  # "Page X of Y" -> Y
    text_sha256: str
    tables: int
    table_rows: int


@dataclass(frozen=True)
class PdfAssessment:
    sha256: str
    size_bytes: int
    status: str                 # OK | CORRUPT | ENCRYPTED | TOO_LARGE | NOT_A_PDF | EMPTY
    page_count: int
    pages: tuple[PageAssessment, ...] = ()
    readability: float = 0.0    # document score: mean page readability, 0 if any page is unreadable weight
    verdict: str = "UNREADABLE" # READABLE | NEEDS_OCR | PARTIAL | UNREADABLE
    missing_pages: tuple[int, ...] = ()
    duplicate_pages: tuple[tuple[int, int], ...] = ()  # (later page, earlier identical page)
    problems: tuple[str, ...] = ()

    @property
    def usable_as_evidence(self) -> bool:
        return self.status == "OK" and self.verdict in {"READABLE", "NEEDS_OCR"} and not self.missing_pages


def sha256_bytes(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _readability(text: str) -> float:
    tokens = text.split()
    if not tokens:
        return 0.0
    good = 0
    for t in tokens:
        letters = sum(c.isalnum() for c in t)
        if _WORD.search(t) and letters / len(t) >= 0.5 and "\ufffd" not in t:
            good += 1
    return round(good / len(tokens), 3)


def assess_pdf(content: bytes, *, min_chars_text_page: int = 40, min_readability: float = 0.6) -> PdfAssessment:
    """Assess ``content``. Never raises on malformed input."""
    digest, size = sha256_bytes(content or b""), len(content or b"")
    if not content:
        return PdfAssessment(digest, 0, "EMPTY", 0, problems=("file is empty",))
    if size > MAX_BYTES:
        return PdfAssessment(digest, size, "TOO_LARGE", 0, problems=("file exceeds the size limit",))
    if not content.lstrip()[:1024].startswith(b"%PDF-"):
        return PdfAssessment(digest, size, "NOT_A_PDF", 0, problems=("missing %PDF header",))
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            import fitz

            doc = fitz.open(stream=content, filetype="pdf")
    except Exception:
        return PdfAssessment(digest, size, "CORRUPT", 0, problems=("PDF cannot be opened",))
    try:
        if doc.needs_pass:
            return PdfAssessment(digest, size, "ENCRYPTED", doc.page_count, problems=("PDF is password-protected",))
        count = doc.page_count
        if count == 0:
            return PdfAssessment(digest, size, "CORRUPT", 0, problems=("PDF has no pages",))
        if count > MAX_PAGES:
            return PdfAssessment(digest, size, "TOO_LARGE", count, problems=("too many pages",))
        tables = _table_counts(content, count)
        pages, problems = [], []
        for i in range(count):
            try:
                page = doc[i]
                text = page.get_text() or ""
                images = bool(page.get_images(full=True))
            except Exception:
                pages.append(PageAssessment(i + 1, 0, 0, 0.0, False, "UNREADABLE", None, None, "", 0, 0))
                problems.append(f"page {i + 1} could not be read")
                continue
            compact = " ".join(text.split())
            read = _readability(compact)
            if len(compact) >= min_chars_text_page and read >= min_readability:
                kind = "TEXT"
            elif len(compact) >= min_chars_text_page:
                kind = "UNREADABLE"  # text layer exists but is garbled
            elif images:
                kind = "NEEDS_OCR"
            else:
                kind = "BLANK"
            m = _PAGE_OF.search(compact)
            t_count, t_rows = tables.get(i, (0, 0))
            pages.append(PageAssessment(
                i + 1, len(compact), len(compact.split()), read, images, kind,
                int(m.group(1)) if m else None, int(m.group(2)) if m else None,
                hashlib.sha256(compact.encode()).hexdigest() if compact else "", t_count, t_rows,
            ))
    finally:
        doc.close()

    missing = _missing_pages(pages, problems)
    dup, seen = [], {}
    for p in pages:
        if p.text_sha256:
            if p.text_sha256 in seen:
                dup.append((p.number, seen[p.text_sha256]))
            else:
                seen[p.text_sha256] = p.number
    if dup:
        problems.append("identical page text appears more than once: " + ", ".join(f"{a}=={b}" for a, b in dup))

    kinds = [p.kind for p in pages]
    scored = [p.readability for p in pages if p.kind == "TEXT"]
    ok_pages = sum(k in {"TEXT", "NEEDS_OCR"} for k in kinds)
    if kinds.count("UNREADABLE") == len(pages) or ok_pages == 0:
        verdict = "UNREADABLE"
    elif "UNREADABLE" in kinds or "BLANK" in kinds:
        verdict = "PARTIAL"
    elif "NEEDS_OCR" in kinds:
        verdict = "NEEDS_OCR"
    else:
        verdict = "READABLE"
    blanks = [p.number for p in pages if p.kind == "BLANK"]
    if blanks:
        problems.append(f"blank page(s): {blanks}")
    bad = [p.number for p in pages if p.kind == "UNREADABLE"]
    if bad:
        problems.append(f"unreadable page(s): {bad}")
    overall = round(sum(scored) / len(pages), 3) if pages else 0.0  # unreadable/scanned pages count as 0
    return PdfAssessment(digest, size, "OK", count, tuple(pages), overall, verdict,
                         tuple(missing), tuple(dup), tuple(problems))


def _missing_pages(pages: list[PageAssessment], problems: list[str]) -> list[int]:
    """Use 'Page X of Y' footers: a short file, a gap or out-of-order numbering means pages are missing."""
    declared = [(p.number, p.declared_page, p.declared_total) for p in pages if p.declared_page]
    if not declared:
        return []
    total = max(t for _, _, t in declared)
    if len({t for _, _, t in declared}) > 1:
        problems.append("pages declare different totals")
    present = {d for _, d, _ in declared}
    missing = [n for n in range(1, total + 1) if n not in present] if len(declared) >= len(pages) - 1 else []
    if len(pages) < total and not missing:
        missing = list(range(len(pages) + 1, total + 1))
    if missing:
        problems.append(f"declared {total} pages but page(s) {missing} are missing")
    return missing


def _table_counts(content: bytes, count: int) -> dict[int, tuple[int, int]]:
    out: dict[int, tuple[int, int]] = {}
    try:
        import fitz

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            with fitz.open(stream=content, filetype="pdf") as doc:
                for i in range(min(count, doc.page_count)):
                    tables = doc[i].find_tables().tables
                    if tables:
                        out[i] = (len(tables), sum(len(t.extract() or []) for t in tables))
    except Exception:
        pass  # table detection is best-effort; page text assessment still stands
    return out


def extract_tables(content: bytes, page_number: int) -> list[dict]:
    """Tables on one page with cell text and bounding boxes (PDF points, origin top-left)."""
    import fitz

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with fitz.open(stream=content, filetype="pdf") as doc:
            if not 1 <= page_number <= doc.page_count:
                raise ValueError("page outside document")
            result = []
            for t in doc[page_number - 1].find_tables().tables:
                result.append({"page": page_number, "bbox": tuple(round(v, 2) for v in t.bbox),
                               "rows": t.extract()})
            return result


def extract_words_with_coordinates(content: bytes, page_number: int) -> list[dict]:
    """Words with bounding boxes for evidence highlighting (text-layer pages only)."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        import fitz

        with fitz.open(stream=content, filetype="pdf") as doc:
            if not 1 <= page_number <= doc.page_count:
                raise ValueError("page outside document")
            return [
                {"page": page_number, "text": w[4], "bbox": tuple(round(v, 2) for v in w[:4])}
                for w in doc[page_number - 1].get_text("words")
            ]


def find_duplicate_documents(documents: dict[str, bytes]) -> list[list[str]]:
    """Group document names whose bytes are identical (same SHA-256)."""
    groups: dict[str, list[str]] = {}
    for name, content in documents.items():
        groups.setdefault(sha256_bytes(content), []).append(name)
    return [sorted(v) for v in groups.values() if len(v) > 1]
