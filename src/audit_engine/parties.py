"""Party extraction (borrower, co-borrowers, guarantors) and cross-document reconciliation.

Line-aware: a party is only recorded when a role label and a name appear in the
same table row / same line / label line + the next non-empty line. Every party
keeps its document, page, the exact source text and a confidence. Nothing is
inferred from prose proximity, and ambiguity is reported instead of guessed.
Verification status starts as UNVERIFIED; only a human reviewer (outside this
module) can mark a party VERIFIED.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, replace
from itertools import combinations

BORROWER, CO_BORROWER, GUARANTOR = "BORROWER", "CO_BORROWER", "GUARANTOR"

_HONORIFIC = r"(?:Mr|Mrs|Ms|Miss|Shri|Smt|Dr|Sri|Kumari)\.?"
_TOKEN = r"[A-Z][a-z]+(?:['\-][A-Z][a-z]+)?|[A-Z]\."
_NAME = rf"(?:{_HONORIFIC}\s+)?(?:{_TOKEN})(?:\s+(?:{_TOKEN})){{1,4}}"
_NAME_RE = re.compile(rf"^{_NAME}$")

# Order matters: more specific first.
_ROLES = [
    (re.compile(r"(?i)^(?:co[\s-]?borrower|co[\s-]?applicant|joint\s+borrower|joint\s+applicant)s?\b"), CO_BORROWER),
    (re.compile(r"(?i)^(?:guarantor|surety|co[\s-]?obligant)s?\b"), GUARANTOR),
    (re.compile(r"(?i)^(?:primary\s+(?:borrower|applicant)|borrower|applicant|principal\s+borrower)s?\b"), BORROWER),
]
# Lines that carry a role word but are NOT a party of the loan.
_EXCLUDE = re.compile(r"(?i)\b(lender|bank|witness|signatory|officer|manager|branch|authori[sz]ed|notary|advocate|valuer|nominee)\b")
_CELL_SPLIT = re.compile(r"\s{2,}|\t|\s\|\s|\|")
_DATE = r"(\d{1,2}[/\-.]\d{1,2}[/\-.]\d{4}|\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4})"
_DOB = re.compile(rf"(?i)\b(?:date\s+of\s+birth|d\.?o\.?b\.?)\b\s*[:\-]?\s*{_DATE}")
_ADDR = re.compile(r"(?i)^(?:residential\s+|permanent\s+|correspondence\s+)?address\s*[:\-]\s*(.{10,200})$")
_LOANREF = re.compile(r"(?i)\bloan\s*(?:account\s*)?(?:no|number|ref(?:erence)?)\.?\s*[:#\-]?\s*([A-Z0-9][A-Z0-9/\-]{5,24})\b")
_CAPACITY = re.compile(r"(?i)^(?:individual|sole|joint|jointly|proprietor|karta|guarantor|co-?applicant|co-?borrower|primary|applicant|owner|director|partner)\b")


@dataclass(frozen=True)
class Party:
    name: str
    role: str
    document: str
    page: int
    source_text: str
    confidence: float
    capacity: str = ""
    dob: str = ""
    dob_evidence: str = ""
    address: str = ""
    address_evidence: str = ""
    verification_status: str = "UNVERIFIED"


@dataclass(frozen=True)
class Reference:
    value: str
    document: str
    page: int
    source_text: str


@dataclass(frozen=True)
class Extraction:
    parties: tuple[Party, ...]
    loan_references: tuple[Reference, ...]
    issues: tuple[str, ...]


_NOT_NAME_WORDS = {
    "not", "applicable", "nil", "none", "same", "above", "below", "details", "detail", "loan", "amount", "bank",
    "limited", "ltd", "pvt", "private", "finance", "housing", "agreement", "letter", "sanction", "schedule",
    "address", "name", "date", "capacity", "role", "individual", "joint", "the", "and", "as", "per", "to", "be",
    "provided", "mentioned", "na", "tbd", "refer", "attached", "company", "corporation", "trust", "branch",
}


def _clean_name(raw: str) -> str | None:
    text = " ".join(raw.strip(" :-|,;").split())
    text = re.sub(rf"^{_HONORIFIC}\s+", "", text)
    if not _NAME_RE.fullmatch(text):
        return None
    if any(t.rstrip(".").lower() in _NOT_NAME_WORDS for t in text.split()):
        return None
    return text


def _role_of(label: str) -> str | None:
    label = label.strip(" :-|")
    if _EXCLUDE.search(label):
        return None
    for rx, role in _ROLES:
        if rx.match(label):
            return role
    return None


def _cells(line: str) -> list[str]:
    return [c.strip() for c in _CELL_SPLIT.split(line) if c.strip()]


def extract_parties(pages: list[str], document: str) -> Extraction:
    """``pages`` is a list of page texts (index 0 = page 1)."""
    parties: list[Party] = []
    refs: list[Reference] = []
    issues: list[str] = []
    for page_no, text in enumerate(pages, 1):
        lines = [ln.rstrip() for ln in text.replace("\f", "\n").splitlines()]
        last_idx: int | None = None  # index in parties of the most recent party on this page
        last_line = -99
        i = 0
        while i < len(lines):
            line = lines[i].strip()
            i += 1
            if not line:
                continue
            m = _LOANREF.search(line)
            if m and any(ch.isdigit() for ch in m.group(1)):
                refs.append(Reference(m.group(1), document, page_no, line))
            found = _party_from_line(line, lines, i, document, page_no)
            if found:
                party, consumed = found
                parties.append(party)
                last_idx, last_line = len(parties) - 1, i
                i += consumed
                continue
            if last_idx is not None and i - last_line <= 6:
                d = _DOB.search(line)
                a = _ADDR.match(line)
                cur = parties[last_idx]
                if d and not cur.dob:
                    parties[last_idx] = replace(cur, dob=d.group(1), dob_evidence=line)
                elif a and not cur.address:
                    parties[last_idx] = replace(cur, address=a.group(1).strip(), address_evidence=line)
            elif _DOB.search(line) or _ADDR.match(line):
                issues.append(f"{document} p{page_no}: date of birth/address not attributed to any party: {line[:60]}")
    return Extraction(tuple(parties), tuple(refs), tuple(issues))


def _party_from_line(line: str, lines: list[str], next_idx: int, document: str, page: int):
    # 1) "Label: Name" or "Label - Name"
    m = re.match(r"^([A-Za-z][A-Za-z \-/]{2,40}?)\s*[:\-]\s*(.+)$", line)
    if m:
        label_part, value = m.group(1), m.group(2)
        # same-line neighbouring label ("Borrower: A | Co-borrower: B") is split by cells
        cells = _cells(line)
        if len(cells) > 1 and all(":" in c for c in cells):
            parts = []
            for c in cells:
                lab, _, val = c.partition(":")
                r = _role_of(lab)
                n = _clean_name(val)
                if r and n:
                    parts.append((r, n, c))
            if len(parts) == 1:
                r, n, src = parts[0]
                return Party(n, r, document, page, src, 0.9), 0
            return None  # several parties on one line: leave to the table/label-line rules
        role = _role_of(label_part)
        name = _clean_name(re.split(r"\s{2,}|\||\t", value)[0])
        if role and name:
            return Party(name, role, document, page, line, 0.9), 0
    # 2) table row: Role | Name | Capacity
    cells = _cells(line)
    if len(cells) >= 2:
        role = _role_of(cells[0])
        name = _clean_name(cells[1])
        if role and name:
            cap = cells[2] if len(cells) > 2 and _CAPACITY.match(cells[2]) else ""
            if cap and role == BORROWER and re.search(r"(?i)co-?\s*(borrower|applicant)|guarantor", cap):
                return None  # contradictory capacity: do not guess
            if cap and role == GUARANTOR and re.search(r"(?i)^(co-?borrower|co-?applicant)", cap):
                return None
            return Party(name, role, document, page, line, 0.9, capacity=cap), 0
    # 3) role label alone on a line, name on the next non-empty line
    role = _role_of(line) if len(line) <= 40 and ":" not in line else None
    if role:
        j = next_idx
        while j < len(lines) and not lines[j].strip():
            j += 1
        if j < len(lines):
            nxt = lines[j].strip()
            if len(_cells(nxt)) == 1 and _role_of(nxt) is None:
                name = _clean_name(nxt)
                if name:
                    return Party(name, role, document, page, f"{line} / {nxt}", 0.8), j - next_idx + 1
    return None


# ------------------------------------------------------------------ reconciliation
def normalise_name(name: str) -> str:
    n = re.sub(rf"^{_HONORIFIC}\s+", "", name.strip())
    n = re.sub(r"[^A-Za-z\s'\-]", " ", n)
    return " ".join(n.lower().split())


def _initial_match(a: list[str], b: list[str]) -> bool:
    """Same surname, and every given-name token matches fully or by initial."""
    if not a or not b or a[-1] != b[-1] or len(a) != len(b):
        return False
    pairs = list(zip(a[:-1], b[:-1]))
    return bool(pairs) and all(x == y or (len(x) == 1 and y.startswith(x)) or (len(y) == 1 and x.startswith(y)) for x, y in pairs)


def name_relation(a: str, b: str) -> str:
    """EXACT | SAME_TOKENS (re-ordered) | POSSIBLE (initials) | DIFFERENT."""
    na, nb = normalise_name(a), normalise_name(b)
    ta, tb = [t.rstrip(".") for t in na.split()], [t.rstrip(".") for t in nb.split()]
    if na == nb:
        return "EXACT"
    if sorted(ta) == sorted(tb):
        return "SAME_TOKENS"
    if _initial_match(ta, tb):
        return "POSSIBLE"
    return "DIFFERENT"


@dataclass(frozen=True)
class Identity:
    names: tuple[str, ...]
    roles: tuple[str, ...]
    documents: tuple[str, ...]
    status: str          # CONSISTENT | NEEDS_REVIEW | ROLE_CONFLICT
    notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class Reconciliation:
    identities: tuple[Identity, ...]
    conflicts: tuple[str, ...]


def reconcile_parties(per_document: dict[str, list[Party]]) -> Reconciliation:
    """Group parties across documents into identities and flag every disagreement."""
    flat = [p for plist in per_document.values() for p in plist]
    groups: list[list[Party]] = []
    possible: set[int] = set()
    for p in flat:
        placed = False
        for gi, g in enumerate(groups):
            rel = name_relation(p.name, g[0].name)
            if rel in {"EXACT", "SAME_TOKENS"}:
                g.append(p); placed = True; break
            if rel == "POSSIBLE":
                g.append(p); possible.add(gi); placed = True; break
        if not placed:
            groups.append([p])

    identities, conflicts = [], []
    for gi, g in enumerate(groups):
        names = tuple(sorted({p.name for p in g}))
        roles = tuple(sorted({p.role for p in g}))
        docs = tuple(sorted({p.document for p in g}))
        notes, status = [], "CONSISTENT"
        if len(names) > 1:
            notes.append("name written differently: " + "; ".join(names))
            if gi in possible or any(name_relation(a, b) != "EXACT" for a, b in combinations(names, 2)):
                status = "NEEDS_REVIEW"
        if len(roles) > 1:
            status = "ROLE_CONFLICT"
            msg = f"{names[0]} appears as {', '.join(roles)} in {', '.join(docs)}"
            notes.append(msg); conflicts.append(msg)
        if len(docs) == 1 and len(per_document) > 1:
            notes.append("appears in only one document")
        identities.append(Identity(names, roles, docs, status, tuple(notes)))

    # Same role slot filled by different people across documents (e.g. two different primary borrowers)
    for role in (BORROWER,):
        owners = [i for i in identities if role in i.roles]
        if len(owners) > 1:
            conflicts.append(f"{len(owners)} different people are named {role}: " + "; ".join(i.names[0] for i in owners))
    return Reconciliation(tuple(identities), tuple(conflicts))


def mark_corroborated(per_document: dict[str, list[Party]]) -> dict[str, list[Party]]:
    """Parties whose identity is CONSISTENT across >=2 documents become CORROBORATED (still not human-VERIFIED)."""
    rec = reconcile_parties(per_document)
    ok = {n for i in rec.identities if i.status == "CONSISTENT" and len(i.documents) >= 2 for n in i.names}
    return {d: [replace(p, verification_status="CORROBORATED") if p.name in ok else p for p in plist]
            for d, plist in per_document.items()}
