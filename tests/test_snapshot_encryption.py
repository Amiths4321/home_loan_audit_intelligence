"""Snapshot encryption: the real helpers in app_v3_themed.py, loaded by AST.

Uses a synthetic key generated in the test. Nothing here touches the database
or a real HERON_DATA_KEY.
"""

import ast
import json
import os
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[1] / "app_v3_themed.py"
HELPERS = {"_cipher", "_protect", "_unprotect", "_protect_text", "_unprotect_text"}


def _load_helpers():
    tree = ast.parse(APP.read_text(encoding="utf-8"))
    nodes = []
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            getattr(t, "id", "") == "ENC_PREFIX" for t in node.targets
        ):
            nodes.append(node)
        if isinstance(node, ast.FunctionDef) and node.name in HELPERS:
            nodes.append(node)
    module = ast.Module(body=nodes, type_ignores=[])
    ns = {"os": os, "json": json}
    exec(compile(module, str(APP), "exec"), ns)
    return ns


@pytest.fixture
def helpers(monkeypatch):
    pytest.importorskip("cryptography")
    from cryptography.fernet import Fernet

    monkeypatch.setenv("HERON_DATA_KEY", Fernet.generate_key().decode("ascii"))
    return _load_helpers()


def test_snapshot_is_encrypted_when_key_set(helpers):
    snapshot = {"loan_reference": "XXXX1234", "findings": [{"title": "Synthetic"}]}
    stored = helpers["_protect_text"](json.dumps(snapshot))
    assert stored.startswith("HERONENC1:")
    assert "Synthetic" not in stored
    assert json.loads(helpers["_unprotect_text"](stored)) == snapshot


def test_legacy_plaintext_snapshot_stays_readable(helpers):
    legacy = json.dumps({"loan_reference": "XXXX1234"})
    assert json.loads(helpers["_unprotect_text"](legacy)) == {"loan_reference": "XXXX1234"}


def test_plaintext_written_without_key(monkeypatch):
    pytest.importorskip("cryptography")
    monkeypatch.delenv("HERON_DATA_KEY", raising=False)
    helpers = _load_helpers()
    text = json.dumps({"a": 1})
    assert helpers["_protect_text"](text) == text


def test_encrypted_snapshot_without_key_is_refused(helpers, monkeypatch):
    stored = helpers["_protect_text"](json.dumps({"a": 1}))
    monkeypatch.delenv("HERON_DATA_KEY", raising=False)
    with pytest.raises(RuntimeError):
        helpers["_unprotect_text"](stored)
