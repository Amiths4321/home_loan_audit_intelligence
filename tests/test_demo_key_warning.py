"""Demo encryption-key warning and legacy plaintext read-through (synthetic values only)."""
import json
from pathlib import Path

import pytest

from src.security.data_encryption import DEMO_KEY_WARNING, demo_key_warning


def test_warning_in_demo_without_key():
    assert demo_key_warning({"HERON_AUTH_MODE": "demo"}) == DEMO_KEY_WARNING


def test_no_warning_in_demo_with_key():
    assert demo_key_warning({"HERON_AUTH_MODE": "demo", "HERON_DATA_KEY": "x"}) is None


def test_blank_key_counts_as_missing():
    assert demo_key_warning({"HERON_AUTH_MODE": "demo", "HERON_DATA_KEY": "  "}) == DEMO_KEY_WARNING


def test_no_warning_outside_demo():
    assert demo_key_warning({"HERON_AUTH_MODE": "keycloak"}) is None
    assert demo_key_warning({}) is None


def test_legacy_plaintext_snapshot_reads_with_key_configured(monkeypatch):
    pytest.importorskip("cryptography")
    from cryptography.fernet import Fernet
    import ast

    monkeypatch.setenv("HERON_DATA_KEY", Fernet.generate_key().decode("ascii"))
    app = Path(__file__).resolve().parents[1] / "app_v3_themed.py"
    tree = ast.parse(app.read_text(encoding="utf-8"))
    names = {"_cipher", "_protect", "_unprotect", "_protect_text", "_unprotect_text"}
    nodes = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names]
    nodes += [n for n in tree.body if isinstance(n, ast.Assign)
              and any(getattr(t, "id", "") == "ENC_PREFIX" for t in n.targets)]
    ns = {"os": __import__("os"), "json": json}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(app), "exec"), ns)
    legacy = json.dumps({"loan_reference": "XXXX1234"})
    assert json.loads(ns["_unprotect_text"](legacy)) == {"loan_reference": "XXXX1234"}
