"""Masking of personal identifiers in text (Step 2). Pure functions.

Shows only the last four characters or digits of each identifier. Used before any output (findings
text, reports, extraction previews). Patterns are conservative: a value is masked only when its
shape matches and, where the shape is generic (account numbers), a keyword precedes it.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

KEEP = 4
_PAN = re.compile(r"\b[A-Z]{5}[0-9]{4}[A-Z]\b")
_AADHAAR = re.compile(r"\b(?:\d{4}[ -]?){2}\d{4}\b")
_ACCOUNT = re.compile(r"(?i)\b(a/c|a\/c|acc(?:ount)?(?:\s*(?:no|number))?\.?)\s*[:#-]?\s*((?:\d[ -]?){8,17}\d)\b")
_PHONE = re.compile(r"(?<!\d)(?:\+91[ -]?)?([6-9]\d{4}[ -]?\d{5})(?!\d)")
_EMAIL = re.compile(r"\b([A-Za-z0-9._%+-]+)@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")


def _keep_last(value: str, keep: int = KEEP) -> str:
    if len(value) <= keep:
        return "*" * len(value)
    return "*" * (len(value) - keep) + value[-keep:]


def mask_pan(pan: str) -> str:
    return _keep_last(pan.strip().upper())


def mask_aadhaar(aadhaar: str) -> str:
    digits = re.sub(r"\D", "", aadhaar)
    return _keep_last(digits)


def mask_account(account: str) -> str:
    digits = re.sub(r"\D", "", account)
    return _keep_last(digits)


def mask_phone(phone: str) -> str:
    digits = re.sub(r"\D", "", phone)
    return _keep_last(digits)


def mask_email(email: str) -> str:
    local, _, domain = email.partition("@")
    hidden = local[:1] + "*" * max(0, len(local) - 1)
    return f"{hidden}@{domain}"


@dataclass(frozen=True)
class MaskReport:
    text: str
    counts: dict


def mask_text(text: str) -> MaskReport:
    """Mask every identifier of a known shape. Returns the masked text and counts per kind."""
    counts = {"pan": 0, "aadhaar": 0, "account": 0, "phone": 0, "email": 0}

    def sub(pattern, kind, repl):
        nonlocal text

        def _r(m):
            counts[kind] += 1
            return repl(m)

        text = pattern.sub(_r, text)

    sub(_PAN, "pan", lambda m: mask_pan(m.group(0)))
    sub(_AADHAAR, "aadhaar", lambda m: mask_aadhaar(m.group(0)))
    sub(_ACCOUNT, "account", lambda m: m.group(1) + " " + mask_account(m.group(2)))
    sub(_PHONE, "phone", lambda m: mask_phone(m.group(0)))
    sub(_EMAIL, "email", lambda m: mask_email(m.group(0)))
    return MaskReport(text=text, counts=counts)


def mask_frame(frame, columns):
    """Copy of a DataFrame with the named text columns masked. The original frame is not changed."""
    out = frame.copy()
    for col in columns:
        if col in out.columns:
            out[col] = out[col].map(lambda v: mask_text(v).text if isinstance(v, str) else v)
    return out
