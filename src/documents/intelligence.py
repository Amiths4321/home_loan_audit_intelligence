"""Document intelligence rules (Stage 2, pure logic, no database).

* confidence_band: maps an extraction confidence to HIGH / MEDIUM / LOW / NONE.
* completeness: which required document types are present and which are missing.
* duplicate_pairs: exact duplicate files (same SHA-256) as (document, duplicate_of)
  pairs, in the shape stored by document_duplicate_links.

Thresholds are demo defaults; they are parameters so the business can set them.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Iterable, Mapping

HIGH_THRESHOLD = 0.85
MEDIUM_THRESHOLD = 0.60


@dataclass(frozen=True)
class Completeness:
    present: tuple[str, ...]
    missing: tuple[str, ...]
    percent: float


@dataclass(frozen=True)
class DuplicatePair:
    document_id: str
    duplicate_of_document_id: str
    sha256: str


def confidence_band(confidence: float | None, *, high: float = HIGH_THRESHOLD,
                    medium: float = MEDIUM_THRESHOLD) -> str:
    """HIGH at or above `high`, MEDIUM at or above `medium`, LOW below, NONE when unknown."""
    if confidence is None:
        return "NONE"
    value = float(confidence)
    if not 0.0 <= value <= 1.0:
        raise ValueError("confidence must be between 0 and 1")
    if value >= high:
        return "HIGH"
    if value >= medium:
        return "MEDIUM"
    return "LOW"


def completeness(required: Iterable[str], identified: Iterable[str]) -> Completeness:
    """Compare required document types with the types identified in the case.

    Matching is case-insensitive and ignores surrounding spaces. Duplicates in either
    list count once. An empty requirement list is 100% complete.
    """
    req = []
    seen = set()
    for name in required:
        key = str(name).strip().casefold()
        if key and key not in seen:
            seen.add(key)
            req.append(str(name).strip())
    have = {str(n).strip().casefold() for n in identified if str(n).strip()}
    present = tuple(r for r in req if r.casefold() in have)
    missing = tuple(r for r in req if r.casefold() not in have)
    percent = 100.0 if not req else round(100.0 * len(present) / len(req), 1)
    return Completeness(present=present, missing=missing, percent=percent)


def duplicate_pairs(files: Mapping[str, str]) -> list[DuplicatePair]:
    """Exact duplicates from a {document_id: sha256} map.

    The first document (sorted by id) in each identical group is the original; every
    other member is paired to it. Returns no pairs for unique files.
    """
    groups: dict[str, list[str]] = defaultdict(list)
    for doc_id, digest in files.items():
        digest = (digest or "").strip().lower()
        if len(digest) == 64:
            groups[digest].append(doc_id)
    pairs: list[DuplicatePair] = []
    for digest, members in groups.items():
        if len(members) < 2:
            continue
        original, *others = sorted(members)
        pairs.extend(DuplicatePair(document_id=d, duplicate_of_document_id=original, sha256=digest)
                     for d in others)
    return sorted(pairs, key=lambda p: (p.duplicate_of_document_id, p.document_id))
