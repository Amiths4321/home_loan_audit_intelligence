"""Routes between the new Main UI and the existing Developer UI."""
from dataclasses import dataclass
from typing import Callable, Collection, Sequence

import streamlit as st

from .access import can_use_developer_ui, new_ui_enabled
from .theme import apply_theme

VIEW, PAGE = "heron_view", "heron_page"


@dataclass(frozen=True)
class Screen:
    section: str                      # e.g. "Workspace"
    label: str                        # e.g. "Reports"
    render: Callable[[], None]        # existing business screen
    roles: Collection[str] = ()       # empty = every signed-in role
    icon: str = ":material/chevron_right:"

    @property
    def key(self) -> str:
        return f"{self.section}/{self.label}"


def _set(name: str, value: str) -> None:
    st.session_state[name] = value


def run(roles, legacy_ui: Callable[[], None], screens: Sequence[Screen] = ()) -> None:
    """Call only AFTER authentication has succeeded."""
    # Until the new UI is switched on and has screens, behaviour is unchanged.
    if not new_ui_enabled() or not screens:
        legacy_ui()
        return

    developer = can_use_developer_ui(roles)   # re-checked on every rerun
    if st.session_state.get(VIEW) == "developer":
        if developer:
            st.sidebar.button("Return to Main UI", icon=":material/arrow_back:",
                              on_click=_set, args=(VIEW, "main"))
            legacy_ui()
            return
        st.session_state[VIEW] = "main"

    apply_theme()
    held = set(roles or ())
    allowed = {s.key: s for s in screens if not s.roles or held & set(s.roles)}
    if not allowed:
        st.error("Your account has no screens assigned. Contact your administrator.")
    elif st.session_state.get(PAGE) not in allowed:
        st.session_state[PAGE] = next(iter(allowed))
    active = allowed.get(st.session_state.get(PAGE))

    with st.sidebar:
        st.markdown("**HeronIDP**  \nHome Loan Audit Intelligence")
        section = None
        for screen in allowed.values():
            if screen.section != section:
                section = screen.section
                st.caption(section)
            st.button(screen.label, key=f"nav_{screen.key}", icon=screen.icon,
                      type="primary" if screen is active else "secondary",
                      use_container_width=True, on_click=_set, args=(PAGE, screen.key))
        if developer:
            st.divider()
            st.button("Developer Console", key="dev_console", type="secondary",
                      icon=":material/code:", on_click=_set, args=(VIEW, "developer"))

    if active:
        st.markdown(f'<div class="crumb">{active.section} / {active.label}</div>',
                    unsafe_allow_html=True)   # labels are developer-defined constants
        st.title(active.label)
        active.render()
