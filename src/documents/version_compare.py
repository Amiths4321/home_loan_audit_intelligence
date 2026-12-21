"""Compare two versions of a document without modifying either (read-only)."""
from __future__ import annotations

import difflib
from dataclasses import dataclass

from src.documents.pdf_quality import assess_pdf, sha256_bytes

MAX_DIFF_LINES = 40


@dataclass(frozen=True)
class PageChange:
    page: int
    change: str           # CHANGED | ADDED | REMOVED
    diff: tuple[str, ...] = ()


@dataclass(frozen=True)
class VersionComparison:
    identical: bool
    old_sha256: str
    new_sha256: str
    old_pages: int
    new_pages: int
    size_delta: int
    page_changes: tuple[PageChange, ...]
    notes: tuple[str, ...] = ()

    @property
    def reliable(self) -> bool:
        return not self.notes


def _page_texts(content: bytes) -> list[str]:
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        import fitz

        with fitz.open(stream=content, filetype="pdf") as doc:
            return [p.get_text() or "" for p in doc]


def compare_versions(old: bytes, new: bytes) -> VersionComparison:
    """Byte-identical versions short-circuit; PDFs are compared page by page on text.

    A version that cannot be read is reported in ``notes`` (comparison unreliable);
    it is never reported as 'unchanged'."""
    o_sha, n_sha = sha256_bytes(old), sha256_bytes(new)
    if o_sha == n_sha:
        return VersionComparison(True, o_sha, n_sha, 0, 0, 0, ())
    ao, an = assess_pdf(old), assess_pdf(new)
    notes = []
    for label, a in (("old", ao), ("new", an)):
        if a.status != "OK":
            notes.append(f"{label} version is not a readable PDF ({a.status})")
    if notes:
        return VersionComparison(False, o_sha, n_sha, ao.page_count, an.page_count, len(new) - len(old), (), tuple(notes))
    to, tn = _page_texts(old), _page_texts(new)
    changes = []
    for i in range(max(len(to), len(tn))):
        if i >= len(to):
            changes.append(PageChange(i + 1, "ADDED"))
        elif i >= len(tn):
            changes.append(PageChange(i + 1, "REMOVED"))
        elif " ".join(to[i].split()) != " ".join(tn[i].split()):
            d = difflib.unified_diff(to[i].splitlines(), tn[i].splitlines(), "old", "new", lineterm="", n=0)
            changes.append(PageChange(i + 1, "CHANGED", tuple(list(d)[:MAX_DIFF_LINES])))
    if not changes:
        notes.append("bytes differ but extracted text is identical (metadata, images or layout may differ)")
    return VersionComparison(False, o_sha, n_sha, len(to), len(tn), len(new) - len(old), tuple(changes), tuple(notes))
