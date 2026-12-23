"""Upload validation and approver access (Step 7). Pure logic; the malware scan is called by the caller.

* validate_upload: extension allowlist, size limit, and file signature (magic bytes) must agree.
  A file whose contents do not match its extension is refused, even if the extension is allowed.
* can_approve_regulatory_rule: only a principal with the REGULATORY_APPROVER role may approve a rule.
  Demo mapping: the admin role. Editing rule text is a separate permission and is not sufficient.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

ALLOWED_EXTENSIONS = {".pdf", ".docx", ".xlsx", ".png", ".jpg", ".jpeg"}
MAX_BYTES = 20 * 1024 * 1024
_SIGNATURES = {
    ".pdf": (b"%PDF-",),
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
    # DOCX and XLSX are ZIP containers
    ".docx": (b"PK\x03\x04",),
    ".xlsx": (b"PK\x03\x04",),
}
APPROVER_ROLES = frozenset({"REGULATORY_APPROVER"})


class UploadRefused(ValueError):
    pass


@dataclass(frozen=True)
class UploadCheck:
    filename: str
    extension: str
    size: int


def validate_upload(filename: str, content: bytes, max_bytes: int = MAX_BYTES,
                    allowed: Iterable[str] = ALLOWED_EXTENSIONS) -> UploadCheck:
    name = (filename or "").strip()
    if not name or "/" in name or "\\" in name or ".." in name:
        raise UploadRefused("file name is missing or contains a path")
    dot = name.rfind(".")
    ext = name[dot:].lower() if dot > 0 else ""
    if ext not in set(allowed):
        raise UploadRefused(f"file type {ext or '(none)'} is not allowed")
    if not content:
        raise UploadRefused("file is empty")
    if len(content) > max_bytes:
        raise UploadRefused(f"file is larger than {max_bytes} bytes")
    if not any(content.startswith(sig) for sig in _SIGNATURES[ext]):
        raise UploadRefused(f"file contents do not match a {ext} file")
    return UploadCheck(filename=name, extension=ext, size=len(content))


def can_approve_regulatory_rule(roles: Iterable[str]) -> bool:
    """Approver needs the REGULATORY_APPROVER role. Holding the rule-editor role is not enough."""
    return bool(set(roles) & APPROVER_ROLES)
