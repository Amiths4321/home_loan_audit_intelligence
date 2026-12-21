import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).parents[1] / 'Repo_Client'))
import os
import sys
from pathlib import Path
from streamlit.testing.v1 import AppTest

SHELL_DIR = str(Path(__file__).resolve().parent.parent / "heron_ui_shell")


def app(roles, flag="1"):
    os.environ["HERON_NEW_UI"] = flag
    os.environ.pop("HERON_DEVELOPER_ROLE", None)
    shell_dir = SHELL_DIR

    def script(roles, shell_dir):
        import sys
        import streamlit as st

        if shell_dir not in sys.path:
            sys.path.insert(0, shell_dir)

        from heron_ui import Screen, run

        run(
            roles,
            lambda: st.write("LEGACY"),
            [
                Screen("Workspace", "Reports", lambda: st.write("REPORTS")),
                Screen(
                    "Setup", "Job Types", lambda: st.write("JOBS"), ("NATIONAL_ADMIN",)
                ),
            ],
        )

    return AppTest.from_function(script, args=(roles, shell_dir)).run()


def text(at):
    return [m.value for m in at.markdown]


def labels(at):
    return [b.label for b in at.button]


def test_regular_user_gets_main_ui_only():
    at = app(["BRANCH_MAKER"])
    assert "REPORTS" in text(at)
    assert labels(at) == ["Reports"]


def test_forced_session_state_is_rejected():
    at = app(["NATIONAL_ADMIN"])
    at.session_state["heron_view"] = "developer"
    at.session_state["heron_page"] = "Nope/Nope"
    at.run()
    assert "LEGACY" not in text(at) and "REPORTS" in text(at)


def test_developer_can_switch_and_return():
    at = app(["HERON_DEVELOPER"])
    at.button(key="dev_console").click().run()
    assert "LEGACY" in text(at)
    at.button[0].click().run()
    assert "REPORTS" in text(at)


def test_flag_off_keeps_existing_app():
    assert "LEGACY" in text(app(["BRANCH_MAKER"], flag="0"))
