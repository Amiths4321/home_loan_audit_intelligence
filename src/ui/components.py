"""Reusable rendering helpers. Every screen uses these instead of raw HTML."""

import html
from contextlib import contextmanager
import streamlit as st

_TONES = {
    "COMPLETED": "success",
    "APPROVED": "success",
    "RUNNING": "success",
    "CONNECTED": "success",
    "PENDING": "warning",
    "PENDING_REVIEW": "warning",
    "SUBMITTED": "warning",
    "IN_PROGRESS": "info",
    "IN_REVIEW": "info",
    "PROCESSING": "info",
    "REJECTED": "danger",
    "EXCEPTION": "danger",
    "FAILED": "danger",
    "NOT RUNNING": "danger",
    "DISCONNECTED": "danger",
}


def _e(v) -> str:
    return html.escape(str(v))


def page_header(
    title: str, breadcrumb: list[str] | None = None, subtitle: str | None = None
) -> None:
    if breadcrumb:
        st.markdown(
            f'<div class="hx-crumb">{" / ".join(_e(b) for b in breadcrumb)}</div>',
            unsafe_allow_html=True,
        )
    st.markdown(f"<h1>{_e(title)}</h1>", unsafe_allow_html=True)
    if subtitle:
        st.markdown(f'<div class="hx-sub">{_e(subtitle)}</div>', unsafe_allow_html=True)
    else:
        st.write("")


def section_title(text: str) -> None:
    st.markdown(f'<div class="hx-section">{_e(text)}</div>', unsafe_allow_html=True)


def kpi_card(label: str, value, hint: str | None = None) -> None:
    """value=None renders an em dash, so the UI never shows a made-up number."""
    shown = (
        "—"
        if value is None
        else (f"{value:,}" if isinstance(value, int) else _e(value))
    )
    hint_html = f'<div class="hx-kpi-hint">{_e(hint)}</div>' if hint else ""
    st.markdown(
        f'<div class="hx-card"><div class="hx-kpi-label">{_e(label)}</div>'
        f'<div class="hx-kpi-value">{shown}</div>{hint_html}</div>',
        unsafe_allow_html=True,
    )


def kpi_row(items: list[tuple]) -> None:
    """items: [(label, value), (label, value, hint), ...]"""
    for col, item in zip(st.columns(len(items)), items):
        with col:
            kpi_card(*item)


def status_badge(status) -> str:
    """Returns badge HTML for use inside st.markdown(..., unsafe_allow_html=True)."""
    key = str(status or "").upper().strip()
    return f'<span class="hx-badge hx-{_TONES.get(key, "neutral")}">{_e(status or "Unknown")}</span>'


def empty_state(title: str, message: str | None = None) -> None:
    msg = f"<div>{_e(message)}</div>" if message else ""
    st.markdown(
        f'<div class="hx-card hx-empty"><b>{_e(title)}</b>{msg}</div>',
        unsafe_allow_html=True,
    )


@contextmanager
def card():
    with st.container(border=True):
        yield
