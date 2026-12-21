"""The menu is defined once here. Items are filtered by role AND by whether the screen exists."""

from dataclasses import dataclass
from typing import Callable
import streamlit as st

ALL_ROLES = frozenset(
    {
        "NATIONAL_ADMIN",
        "ZONAL_AUDITOR",
        "REGIONAL_AUDITOR",
        "BRANCH_MAKER",
        "AUDIT_CHECKER",
        "HERON_DEVELOPER",
    }
)
ADMIN = frozenset({"NATIONAL_ADMIN", "HERON_DEVELOPER"})
AUDITORS = frozenset(
    {"NATIONAL_ADMIN", "ZONAL_AUDITOR", "REGIONAL_AUDITOR", "AUDIT_CHECKER", "HERON_DEVELOPER"}
)


@dataclass(frozen=True)
class NavItem:
    key: str
    label: str
    icon: str
    roles: frozenset


@dataclass(frozen=True)
class NavGroup:
    label: str
    items: tuple


# ADJUST THESE ROLE SETS to match your existing authorization rules exactly.
NAV: tuple[NavGroup, ...] = (
    NavGroup(
        "Workspace",
        (
            NavItem(
                "workspace.overview", "Overview", ":material/dashboard:", ALL_ROLES
            ),
            NavItem(
                "workspace.upload",
                "Loan Document Upload",
                ":material/upload_file:",
                frozenset({"NATIONAL_ADMIN", "BRANCH_MAKER", "HERON_DEVELOPER"}),
            ),
            NavItem(
                "workspace.processing",
                "Document Processing",
                ":material/sync:",
                ALL_ROLES,
            ),
            NavItem(
                "workspace.audit",
                "Audit Workspace",
                ":material/fact_check:",
                AUDITORS | {"BRANCH_MAKER"},
            ),
            NavItem("workspace.reports", "Reports", ":material/bar_chart:", AUDITORS),
        ),
    ),
    NavGroup(
        "Monitoring",
        (
            NavItem(
                "monitoring.overview", "Overview", ":material/monitor_heart:", ADMIN
            ),
            NavItem("monitoring.services", "Ollama & Qdrant", ":material/dns:", ADMIN),
        ),
    ),
    NavGroup(
        "Setup",
        (
            NavItem("setup.job_types", "Job Types", ":material/work:", ADMIN),
            NavItem("setup.audit_types", "Audit Types", ":material/category:", ADMIN),
            NavItem("setup.checklists", "Checklists", ":material/checklist:", ADMIN),
            NavItem(
                "setup.prompts", "Prompt Library", ":material/library_books:", ADMIN
            ),
            NavItem("setup.schema", "Schema Editor", ":material/schema:", ADMIN),
        ),
    ),
)

_STATE_KEY = "hx_nav_page"


def _visible(role: str, registry: dict) -> list[tuple[NavGroup, list[NavItem]]]:
    out = []
    for g in NAV:
        items = [
            i for i in g.items if role in i.roles and i.key in registry
        ]  # hides unfinished screens
        if items:
            out.append((g, items))
    return out


def _allowed(role: str, registry: dict) -> list[str]:
    return [i.key for _, items in _visible(role, registry) for i in items]


def current_page(role: str, registry: dict) -> str | None:
    allowed = _allowed(role, registry)
    page = st.session_state.get(_STATE_KEY)
    if page not in allowed:
        page = allowed[0] if allowed else None
        st.session_state[_STATE_KEY] = page
    return page


def item_for(key: str) -> tuple[NavGroup, NavItem] | None:
    for g in NAV:
        for i in g.items:
            if i.key == key:
                return g, i
    return None


def render_sidebar(role: str, registry: dict, user_display: str = "") -> None:
    active = current_page(role, registry)
    with st.sidebar:
        st.markdown(
            '<div class="hx-brand">HeronIDP</div>'
            '<div class="hx-brand-sub">Home Loan Audit Intelligence</div>',
            unsafe_allow_html=True,
        )
        for group, items in _visible(role, registry):
            with st.expander(group.label, expanded=any(i.key == active for i in items)):
                for item in items:
                    if st.button(
                        f"{item.icon}  {item.label}",
                        key=f"nav_{item.key}",
                        type="primary" if item.key == active else "secondary",
                        use_container_width=True,
                    ):
                        st.session_state[_STATE_KEY] = item.key
                        st.rerun()
        if user_display:
            st.markdown(
                f'<div class="hx-user">{user_display}<br>'
                f'<span style="opacity:.7">{role.replace("_", " ").title()}</span></div>',
                unsafe_allow_html=True,
            )


def route(role: str, registry: dict[str, Callable[[], None]]) -> None:
    """Renders ONLY the selected screen. Re-checks the role on every run, not just in the menu."""
    page = current_page(role, registry)
    if page is None:
        st.warning("Your role has no screens assigned. Contact your administrator.")
        return
    found = item_for(page)
    if found is None or role not in found[1].roles:
        st.error("You are not authorised to view this screen.")
        return
    registry[page]()
