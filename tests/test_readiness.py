from unittest.mock import Mock

from fastapi.testclient import TestClient

from src.api.main import app
from src.db.session import get_db


def test_ready_returns_200_when_database_query_succeeds():
    database = Mock()
    app.dependency_overrides[get_db] = lambda: database
    try:
        response = TestClient(app).get("/ready")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["checks"]["database"] == "connected"
    database.execute.assert_called_once()


def test_ready_returns_503_when_database_query_fails():
    database = Mock()
    database.execute.side_effect = RuntimeError("database unavailable")
    app.dependency_overrides[get_db] = lambda: database
    try:
        response = TestClient(app).get("/ready")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 503
    assert response.json()["detail"] == "Database readiness check failed"
    database.rollback.assert_called_once()
