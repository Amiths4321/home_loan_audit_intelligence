from unittest.mock import Mock

from fastapi.testclient import TestClient

from src.api.main import app
from src.db.session import get_db
from src.storage.backend import get_storage_backend


def test_ready_returns_200_when_database_query_succeeds():
    database = Mock()
    storage = Mock()
    storage.health_check.return_value = True
    app.dependency_overrides[get_db] = lambda: database
    app.dependency_overrides[get_storage_backend] = lambda: storage
    try:
        response = TestClient(app).get("/ready")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["checks"]["database"] == "connected"
    assert response.json()["checks"]["document_storage"] == "connected"
    database.execute.assert_called_once()


def test_ready_returns_503_when_database_query_fails():
    database = Mock()
    storage = Mock()
    storage.health_check.return_value = True
    database.execute.side_effect = RuntimeError("database unavailable")
    app.dependency_overrides[get_db] = lambda: database
    app.dependency_overrides[get_storage_backend] = lambda: storage
    try:
        response = TestClient(app).get("/ready")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 503
    assert response.json()["detail"] == "Database readiness check failed"
    database.rollback.assert_called_once()


def test_ready_returns_503_when_document_storage_is_unavailable():
    database = Mock()
    storage = Mock()
    storage.health_check.return_value = False
    app.dependency_overrides[get_db] = lambda: database
    app.dependency_overrides[get_storage_backend] = lambda: storage
    try:
        response = TestClient(app).get("/ready")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 503
    assert response.json()["detail"] == "Document storage readiness check failed"


def test_api_sends_security_headers():
    from fastapi.testclient import TestClient
    from src.api.main import app

    r = TestClient(app).get("/definitely-not-a-route")
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["X-Frame-Options"] == "DENY"
    assert r.headers["Cache-Control"] == "no-store"
