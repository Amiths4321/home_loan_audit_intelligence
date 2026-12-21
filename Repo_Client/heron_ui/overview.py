"""Role-scoped Home Loan Audit Intelligence dashboard.

Input contract (unchanged): ``data`` is a mapping with
  data_available : bool
  scope_note     : str, optional
  numbers        : [(label, value), ...]
  charts         : {chart_key: [(label, value), ...]}
For ``turnaround_days`` each value is one case's duration in days.

Layout of this module: styling, chart registry, data preparation (pure
functions), figure building, Streamlit rendering. It queries no database and
never substitutes sample values; visibility and period filtering stay upstream.
"""

from __future__ import annotations

import inspect
import math
import numbers as _numbers
import re
from decimal import Decimal
from html import escape

import streamlit as st

try:
    import plotly.graph_objects as go
except ImportError:
    go = None

# ---------------------------------------------------------------- styling ----
NAVY, SLATE, TEAL = "#17324D", "#315B7D", "#3C8D9E"
SUCCESS, WARNING, CRITICAL, PURPLE = "#398568", "#D49A45", "#C96C64", "#8175A8"
TEXT, MUTED, GRID, BORDER = "#243447", "#667788", "#E8EDF2", "#E1E7ED"
BG, PLOT = "#F4F6F8", "#FFFFFF"
PALETTE = [SLATE, TEAL, PURPLE, NAVY, "#7FA7C4", "#9AA8B6"]
GREEN, GREEN_DARK = SUCCESS, "#2B6650"  # kept for any existing imports
FONT = "Inter, Segoe UI, Arial, sans-serif"
CHART_HEIGHT = 340
TOP_N = 10

CSS = f"""<style>
.stApp {{ background:{BG}; }}
.stApp [data-testid="stMainBlockContainer"], .stApp .block-container {{
  max-width:100% !important; padding:3.5rem clamp(1rem,2vw,2.25rem) 2rem !important; }}
.hid-head {{ border-bottom:1px solid {BORDER}; padding-bottom:10px; }}
.hid-head h1 {{ color:{NAVY}; font-size:28px; line-height:1.2; margin:0; padding:0; }}
.hid-head p {{ color:{MUTED}; font-size:15px; margin:4px 0 0; }}
.hid-kpis {{ display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:14px; margin:4px 0 8px; }}
.hid-kpi {{ background:#FFF; border:1px solid {BORDER}; border-left:4px solid {SLATE};
  border-radius:10px; padding:14px 18px; min-height:104px; box-shadow:0 2px 8px rgba(23,50,77,.06); }}
.hid-kpi-label {{ color:{MUTED}; font-size:14px; font-weight:600; }}
.hid-kpi-value {{ color:{NAVY}; font-size:34px; font-weight:750; line-height:1.3;
  font-variant-numeric:tabular-nums; overflow-wrap:anywhere; }}
.hid-kpi-note {{ color:{MUTED}; font-size:12px; }}
.hid-title {{ color:{NAVY}; font-size:17px; font-weight:700; }}
.hid-sub {{ color:{MUTED}; font-size:13px; min-height:20px; }}
.hid-empty {{ height:{CHART_HEIGHT}px; display:flex; align-items:center; justify-content:center;
  color:{MUTED}; font-size:15px; background:#F8FAFB; border-radius:8px; text-align:center; }}
[class*="st-key-hid_card_"] {{ background:#FFF; }}
.stApp [data-baseweb="tab"] p, .stApp [data-testid="stTab"] p {{ font-size:15px; font-weight:600; }}
.stApp [role="tab"][aria-selected="true"], .stApp [role="tab"][aria-selected="true"] p {{ color:{NAVY} !important; }}
.stApp [data-baseweb="tab-highlight"], .stApp .react-aria-SelectionIndicator {{ background-color:{TEAL} !important; }}
@media(max-width:1000px) {{ .hid-kpis {{ grid-template-columns:repeat(2,minmax(0,1fr)); }} }}
@media(max-width:560px) {{ .hid-kpis {{ grid-template-columns:1fr; }} }}
</style>"""

# --------------------------------------------------------------- registry ----
EXEC, OPS, RISK = "Executive Overview", "Operations", "Risk & Findings"
QUALITY, DOCS, ACTIVITY = "Audit Quality", "Documents", "Activity"
SECTIONS = (EXEC, OPS, RISK, QUALITY, DOCS, ACTIVITY)

# (section, data key, title, kind, subtitle: only where the method matters)
CHARTS = [
    (EXEC, "case_status", "Case status", "donut", ""),
    (EXEC, "monthly_intake", "Monthly intake", "line", ""),
    (EXEC, "monthly_completed", "Monthly completions", "column", ""),
    (OPS, "case_ageing", "Pending case ageing", "column", ""),
    (OPS, "due_sla", "Due-date exposure", "donut", ""),
    (RISK, "exception_severity", "Exception severity", "donut", ""),
    (RISK, "exception_category", "Exception categories", "ranked", ""),
    (RISK, "exception_status", "Exception status", "donut", ""),
    (OPS, "exception_ageing", "Open exception ageing", "column", ""),
    (OPS, "exception_assignee", "Exceptions by assignee", "ranked", ""),
    (RISK, "exception_titles", "Frequent exceptions", "ranked", ""),
    (RISK, "manual_severity", "Manual finding severity", "donut", ""),
    (RISK, "manual_category", "Manual finding categories", "ranked", ""),
    (RISK, "manual_status", "Manual finding status", "donut", ""),
    (QUALITY, "field_decisions", "Field review decisions", "donut", ""),
    (QUALITY, "field_severity", "Field review severity", "column", ""),
    (DOCS, "document_types", "Document categories", "donut", "Inferred from metadata"),
    (DOCS, "documents_per_case", "Documents per case", "ranked", ""),
    (DOCS, "document_versions", "Version file types", "donut", ""),
    (DOCS, "document_upload_trend", "Version uploads", "area", ""),
    (OPS, "assignment_load", "Cases by assignee", "ranked", ""),
    (OPS, "workflow_stages", "Workflow stages", "funnel", ""),
    (QUALITY, "turnaround_days", "Turnaround distribution", "histogram",
     "Days from creation to last update"),
    (QUALITY, "turnaround_month", "Average turnaround (days)", "line", ""),
    (ACTIVITY, "audit_actions", "Audit actions", "ranked", ""),
    (ACTIVITY, "reviewer_activity", "Activity by user", "ranked", ""),
]
# Charts that partition every visible case, so their sum must equal Total Files.
RECONCILE_TO_TOTAL = {"case_status", "due_sla"}

# Eight standard KPI slots and the upstream labels accepted for each.
KPI_SLOTS = [
    ("Total Files", ("total files", "total cases", "total audit cases")),
    ("Completed", ("completed", "completed cases", "completed audits")),
    ("In Progress", ("in progress", "cases in progress")),
    ("Overdue", ("overdue", "overdue cases")),
    ("Open Exceptions", ("open exceptions",)),
    ("Critical Findings", ("critical findings",)),
    ("Documents", ("documents", "total documents")),
    ("Average Turnaround", ("average turnaround", "avg turnaround",
                            "average turnaround days")),
]
KPI_ACCENT = {"Completed": SUCCESS, "In Progress": TEAL, "Overdue": CRITICAL,
              "Open Exceptions": WARNING, "Critical Findings": CRITICAL}

# Exact-label colours. Substring matching would paint "Incomplete" as success.
SEMANTIC = {
    **dict.fromkeys(("critical", "overdue", "rejected", "failed", "breached"), CRITICAL),
    **dict.fromkeys(("high", "major", "warning", "due soon", "returned"), WARNING),
    **dict.fromkeys(("medium", "moderate", "pending", "open", "waiting"), PURPLE),
    **dict.fromkeys(("low", "minor", "in progress", "in review", "under review",
                     "assigned", "processing"), TEAL),
    **dict.fromkeys(("completed", "complete", "closed", "resolved", "verified",
                     "approved"), SUCCESS),
}


# ------------------------------------------------------- data preparation ----
def _norm(label):
    return re.sub(r"[\s_\-]+", " ", str(label)).strip().lower().rstrip(".")


def _number(value):
    """Return a finite float, or None when the value is missing or non-numeric."""
    if isinstance(value, bool) or not isinstance(value, (_numbers.Real, Decimal, str)):
        return None
    try:
        result = float(value.replace(",", "") if isinstance(value, str) else value)
    except ValueError:
        return None
    return result if math.isfinite(result) else None


def _pairs(value):
    items = value.items() if isinstance(value, dict) else (value or [])
    return [(str(k), v) for k, v in items]


def _clean(rows):
    """Split rows into usable (label, number) pairs and a count of unusable ones."""
    good = []
    for label, value in rows:
        number = _number(value)
        if number is not None and number >= 0:
            good.append((label, number))
    return good, len(rows) - len(good)


def _fmt(number):
    return f"{number:,.0f}" if float(number).is_integer() else f"{number:,.1f}"


def _kpi_cards(raw):
    """Map upstream numbers onto the standard slots; keep any unrecognised ones."""
    supplied = _pairs(raw)
    used, cards = set(), []
    for title, aliases in KPI_SLOTS:
        match = next((i for i, (label, _) in enumerate(supplied)
                      if i not in used and _norm(label) in aliases), None)
        value = None
        if match is not None:
            used.add(match)
            value = supplied[match][1]
        cards.append((title, value))
    cards += [pair for i, pair in enumerate(supplied) if i not in used]
    return cards


def _display(value):
    if value is None:
        return "—"
    if isinstance(value, str):
        return value
    number = _number(value)
    return "—" if number is None else _fmt(number)


def _prepare(key, kind, rows):
    """Return (rows to plot, footnotes). Never hides records without saying so."""
    good, bad = _clean(rows)
    notes = [f"{bad} missing or invalid value(s) not plotted"] if bad else []
    if kind == "donut" and len(good) > 6:
        kind = "ranked"
    if kind == "ranked":
        good = sorted(good, key=lambda r: r[1], reverse=True)
        if len(good) > TOP_N:
            rest = good[TOP_N:]
            notes.append(f"Top {TOP_N} of {len(good)}; other {len(rest)} total "
                         f"{_fmt(sum(v for _, v in rest))}")
            good = good[:TOP_N]
    return kind, good, notes


def _reconcile(key, rows, total_files):
    total = _number(total_files)
    if key not in RECONCILE_TO_TOTAL or total is None or not rows:
        return None
    good, bad = _clean(rows)
    charted = sum(v for _, v in good)
    if bad or charted == total:
        return None
    return f"Does not reconcile: chart {_fmt(charted)}, Total Files {_fmt(total)}"


# --------------------------------------------------------- figure building ----
def _label_color(label, index=0):
    return SEMANTIC.get(_norm(label), PALETTE[index % len(PALETTE)])


def _short(label, limit=28):
    return label if len(label) <= limit else label[: limit - 1] + "…"


def _base_layout(fig):
    fig.update_layout(
        height=CHART_HEIGHT, margin=dict(l=8, r=36, t=16, b=8),
        paper_bgcolor=PLOT, plot_bgcolor=PLOT,
        font=dict(family=FONT, size=13, color=TEXT),
        hoverlabel=dict(bgcolor=NAVY, font=dict(color="#FFF", size=13)),
        showlegend=False,
    )
    fig.update_xaxes(automargin=True, zeroline=False, gridcolor=GRID)
    fig.update_yaxes(automargin=True, zeroline=False, gridcolor=GRID)
    return fig


def _chart_figure(kind, rows):
    if not rows or go is None:
        return None
    labels = [label for label, _ in rows]
    values = [value for _, value in rows]
    text = [_fmt(v) for v in values]
    semantic = any(_norm(x) in SEMANTIC for x in labels)
    colors = [_label_color(x, i) if semantic else SLATE for i, x in enumerate(labels)]

    if kind == "donut":
        fig = go.Figure(go.Pie(
            labels=labels, values=values, hole=0.64, sort=False, direction="clockwise",
            marker=dict(colors=[_label_color(x, i) for i, x in enumerate(labels)],
                        line=dict(color="#FFF", width=2)),
            text=text, textinfo="text", textposition="inside",
            hovertemplate="<b>%{label}</b><br>%{text} (%{percent})<extra></extra>"))
        _base_layout(fig)
        fig.update_layout(
            showlegend=True,
            legend=dict(orientation="h", x=0.5, xanchor="center", y=-0.02, yanchor="top"),
            annotations=[dict(text=f"<b>{_fmt(sum(values))}</b>", x=0.5, y=0.5,
                              showarrow=False, font=dict(size=26, color=NAVY))])
        return fig

    if kind in ("line", "area"):
        fig = go.Figure(go.Scatter(
            x=labels, y=values, mode="lines+markers+text" if len(rows) <= 12 else "lines+markers",
            text=text, textposition="top center", cliponaxis=False,
            line=dict(color=TEAL, width=3), marker=dict(size=8, color=TEAL),
            fill="tozeroy" if kind == "area" else None, fillcolor="rgba(60,141,158,.14)",
            hovertemplate="<b>%{x}</b><br>%{text}<extra></extra>"))
        fig.update_xaxes(type="category", showgrid=False)
        fig.update_yaxes(rangemode="tozero")
    elif kind == "column":
        fig = go.Figure(go.Bar(
            x=labels, y=values, marker_color=colors, text=text, textposition="outside",
            cliponaxis=False, hovertemplate="<b>%{x}</b><br>%{text}<extra></extra>"))
        fig.update_xaxes(type="category", showgrid=False)
        fig.update_yaxes(rangemode="tozero")
        fig.update_layout(bargap=0.4)
    elif kind == "funnel":
        # Plain values only: stages hold current counts, not a conversion cohort.
        fig = go.Figure(go.Funnel(
            y=labels, x=values, text=text, textinfo="text", marker=dict(color=SLATE),
            hovertemplate="<b>%{y}</b><br>%{text} cases<extra></extra>"))
    elif kind == "histogram":
        fig = go.Figure(go.Histogram(
            x=values, nbinsx=12, marker=dict(color=SLATE, line=dict(color="#FFF", width=1)),
            texttemplate="%{y}", textposition="outside", cliponaxis=False,
            hovertemplate="%{x} days<br>%{y} cases<extra></extra>"))
        fig.update_xaxes(title="Days")
        fig.update_yaxes(title="Cases", rangemode="tozero", showticklabels=False, showgrid=False)
        fig.update_xaxes(showgrid=False)
    else:  # ranked horizontal bar; positions keep similar long labels separate
        positions = list(range(len(rows)))
        fig = go.Figure(go.Bar(
            x=values, y=positions, orientation="h", marker_color=colors,
            text=text, textposition="outside", cliponaxis=False, customdata=labels,
            hovertemplate="<b>%{customdata}</b><br>%{text}<extra></extra>"))
        fig.update_yaxes(tickmode="array", tickvals=positions,
                         ticktext=[_short(x) for x in labels],
                         autorange="reversed", showgrid=False)
        fig.update_xaxes(rangemode="tozero")
        fig.update_layout(bargap=0.35)
    return _base_layout(fig)


# --------------------------------------------------------------- rendering ----
def _supports(function, name):
    return name in inspect.signature(function).parameters


def _empty(message):
    st.markdown(f'<div class="hid-empty">{escape(message)}</div>', unsafe_allow_html=True)


def _render_chart(key, title, kind, subtitle, chart_data, total_files):
    options = {"key": f"hid_card_{key}"} if _supports(st.container, "key") else {}
    with st.container(border=True, **options):
        st.markdown(
            f'<div class="hid-title">{escape(title)}</div>'
            f'<div class="hid-sub">{escape(subtitle)}</div>', unsafe_allow_html=True)
        raw = chart_data.get(key)
        if raw is None:
            return _empty("Data not available")
        rows = _pairs(raw)
        if not rows:
            return _empty("No records")
        kind, plot_rows, notes = _prepare(key, kind, rows)
        mismatch = _reconcile(key, rows, total_files)
        if not plot_rows:
            _empty("No valid values")
        elif kind != "histogram" and not any(v for _, v in plot_rows):
            _empty("All values are zero")
        elif go is None:
            st.error("Plotly is unavailable. Install the project's pinned requirements.")
        else:
            sizing = ({"width": "stretch"} if _supports(st.plotly_chart, "height")
                      else {"use_container_width": True})
            # key: identical figures would otherwise raise a duplicate-ID error.
            # theme=None: the Streamlit theme would override these colours and fonts.
            st.plotly_chart(_chart_figure(kind, plot_rows), key=f"hid_plot_{key}",
                            theme=None, config={"displayModeBar": False, "responsive": True},
                            **sizing)
        for note in notes:
            st.caption(note)
        if mismatch:
            st.warning(mismatch)


def _render_kpis(cards):
    html = []
    for title, value in cards:
        note = '<div class="hid-kpi-note">Not available</div>' if value is None else ""
        html.append(
            f'<div class="hid-kpi" style="border-left-color:{KPI_ACCENT.get(title, SLATE)}">'
            f'<div class="hid-kpi-label">{escape(str(title))}</div>'
            f'<div class="hid-kpi-value">{escape(_display(value))}</div>{note}</div>')
    st.markdown(f'<div class="hid-kpis">{"".join(html)}</div>', unsafe_allow_html=True)


def render(data=None, sample=False):
    """Render role-scoped live dashboard data; ``sample`` is accepted and ignored."""
    data = data or {}
    st.markdown(CSS, unsafe_allow_html=True)
    st.markdown(
        '<div class="hid-head"><h1>Home Loan Audit Intelligence</h1>'
        "<p>Audit workload, risk and turnaround</p></div>", unsafe_allow_html=True)
    if data.get("scope_note"):
        st.caption(str(data["scope_note"]))
    if not data.get("data_available"):
        st.info("No audit cases are available in your authorised scope.")

    cards = _kpi_cards(data.get("numbers"))
    _render_kpis(cards)

    chart_data = data.get("charts") or {}
    total_files = dict(cards[: len(KPI_SLOTS)]).get("Total Files")
    for tab, section in zip(st.tabs(list(SECTIONS)), SECTIONS):
        with tab:
            items = [item for item in CHARTS if item[0] == section]
            for offset in range(0, len(items), 2):
                for column, item in zip(st.columns(2, gap="medium"), items[offset:offset + 2]):
                    with column:
                        _render_chart(*item[1:], chart_data, total_files)
