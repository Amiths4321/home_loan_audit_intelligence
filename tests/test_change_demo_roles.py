"""Role change: store and audit event written together, refused when the audit write fails (temp store, no real DB)."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import change_demo_roles as cdr  # noqa: E402
from src.security import demo_auth  # noqa: E402


class FakeConn:
    def __init__(self, fail=False):
        self.fail, self.committed = fail, False

    def cursor(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, params=()):
        if self.fail:
            raise RuntimeError("audit write failed")

    def commit(self):
        self.committed = True


def _store(tmp_path):
    p = tmp_path / "users.json"
    demo_auth.save_users([{"username": "demo_maker", "roles": ["maker"], "display_name": "M", "password": {}}], p)
    return p


def test_roles_change_and_event_is_written(tmp_path):
    store = _store(tmp_path)
    conn = FakeConn()
    event_id = cdr.change_roles(conn, store_path=store, username="demo_maker", roles=["maker", "checker"],
                                actor="demo_admin")
    assert event_id and conn.committed
    assert json.loads(store.read_text())["users"][0]["roles"] == ["maker", "checker"]


def test_roles_do_not_change_when_the_audit_write_fails(tmp_path):
    store = _store(tmp_path)
    with pytest.raises(RuntimeError):
        cdr.change_roles(FakeConn(fail=True), store_path=store, username="demo_maker",
                         roles=["checker"], actor="demo_admin")
    assert json.loads(store.read_text())["users"][0]["roles"] == ["maker"]


def test_unknown_user_and_unknown_role_are_refused(tmp_path):
    store = _store(tmp_path)
    with pytest.raises(ValueError):
        cdr.change_roles(FakeConn(), store_path=store, username="nobody", roles=["maker"], actor="a")
    with pytest.raises(ValueError):
        cdr.change_roles(FakeConn(), store_path=store, username="demo_maker", roles=["superuser"], actor="a")
