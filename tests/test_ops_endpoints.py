import json
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from src.api import ops_endpoints as ops
from src.api.main import app
from src.db.session import get_db
from src.storage.backend import get_storage_backend


@pytest.fixture
def client():
    yield TestClient(app)
    app.dependency_overrides.clear()


def override(db=None, storage_ok=True):
    storage = Mock()
    storage.health_check.return_value = storage_ok
    app.dependency_overrides[get_db] = lambda: db or Mock()
    app.dependency_overrides[get_storage_backend] = lambda: storage


def test_live_needs_no_dependencies(client):
    r = client.get("/health/live")
    assert r.status_code == 200 and r.json()["status"] == "alive"


def test_ready_ok(client, monkeypatch):
    monkeypatch.setattr(ops, "check_schema", lambda db: "current")
    monkeypatch.delenv("CELERY_BROKER_URL", raising=False)
    override()
    r = client.get("/health/ready")
    assert r.status_code == 200 and r.json()["checks"]["schema"] == "current"


@pytest.mark.parametrize("schema", ["outdated", "missing", "unknown"])
def test_ready_fails_on_schema_problem(client, monkeypatch, schema):
    monkeypatch.setattr(ops, "check_schema", lambda db: schema)
    monkeypatch.delenv("CELERY_BROKER_URL", raising=False)
    override()
    r = client.get("/health/ready")
    assert r.status_code == 503 and r.json()["checks"]["schema"] == schema


def test_ready_fails_when_db_down_and_does_not_leak_error_text(client, monkeypatch):
    db = Mock()
    db.execute.side_effect = RuntimeError("password=hunter2 host=10.0.0.5")
    monkeypatch.delenv("CELERY_BROKER_URL", raising=False)
    override(db)
    r = client.get("/health/ready")
    assert r.status_code == 503 and r.json()["checks"]["database"] == "unreachable"
    assert "hunter2" not in r.text and "10.0.0.5" not in r.text


def test_ready_fails_when_storage_down_or_broker_unreachable(client, monkeypatch):
    monkeypatch.setattr(ops, "check_schema", lambda db: "current")
    monkeypatch.delenv("CELERY_BROKER_URL", raising=False)
    override(storage_ok=False)
    assert client.get("/health/ready").status_code == 503
    override()
    monkeypatch.setenv("CELERY_BROKER_URL", "redis://127.0.0.1:1/0")
    r = client.get("/health/ready")
    assert r.status_code == 503 and r.json()["checks"]["job_broker"] == "unreachable"


def test_existing_probes_unchanged(client):
    assert client.get("/health").json()["status"] == "healthy"


def test_metrics_disabled_without_token_and_protected_with_token(client, monkeypatch):
    override()
    monkeypatch.delenv("METRICS_TOKEN", raising=False)
    assert client.get("/metrics").status_code == 404
    monkeypatch.setenv("METRICS_TOKEN", "s3cr3t-token")
    assert client.get("/metrics").status_code == 401
    assert client.get("/metrics", headers={"Authorization": "Bearer wrong"}).status_code == 401
    r = client.get("/metrics", headers={"Authorization": "Bearer s3cr3t-token"})
    assert r.status_code == 200 and "heronidp_up 1" in r.text and "s3cr3t-token" not in r.text


def test_metrics_report_database_down_without_failing(client, monkeypatch):
    db = Mock()
    db.execute.side_effect = RuntimeError("boom")
    override(db)
    monkeypatch.setenv("METRICS_TOKEN", "t")
    r = client.get("/metrics", headers={"Authorization": "Bearer t"})
    assert r.status_code == 200 and "heronidp_database_up 0" in r.text and "boom" not in r.text


def test_expected_schema_head_matches_migrations():
    assert ops.expected_schema_head() == "e8b5c2d91f47"


def test_schema_check_on_real_postgres(pg_url, pg_engine):
    """Uses only the throw-away test database (no alembic run: migrations/env.py reads the
    configured DATABASE_URL, which must never be touched by a test)."""
    from sqlalchemy.orm import Session

    with Session(pg_engine) as s:
        assert ops.check_schema(s) == "missing"
        s.execute(ops.text("CREATE TABLE alembic_version (version_num varchar(32) NOT NULL PRIMARY KEY)"))
        s.execute(ops.text("INSERT INTO alembic_version VALUES (:v)"), {"v": ops.expected_schema_head()})
        s.commit()
        assert ops.check_schema(s) == "current"
        s.execute(ops.text("UPDATE alembic_version SET version_num='deadbeef'"))
        s.commit()
        assert ops.check_schema(s) == "outdated"
