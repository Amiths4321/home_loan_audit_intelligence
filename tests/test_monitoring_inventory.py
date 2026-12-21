"""Live monitoring checks. Real local HTTP and TCP servers stand in for the services."""
import json
import socket
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from src.monitoring import inventory as inv


class Fake(BaseHTTPRequestHandler):
    routes: dict = {}

    def _reply(self):
        status, body, headers = self.routes.get(self.path, (404, {}, {}))
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        for k, v in headers.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = _reply
    do_POST = _reply

    def log_message(self, *a):
        pass


@pytest.fixture
def server():
    Fake.routes = {}
    srv = HTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}", Fake
    srv.shutdown()


def closed_url():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return f"http://127.0.0.1:{port}"


def test_ollama_running_model_listed_and_embedding_tested(server):
    base, fake = server
    fake.routes = {
        "/api/tags": (200, {"models": [{"name": "qwen3-vl:8b-instruct"}]}, {}),
        "/api/embed": (200, {"embeddings": [[0.1, 0.2, 0.3]]}, {}),
    }
    rows, running = inv.check_ollama(base, "qwen3-vl:8b-instruct", "embed-x")
    by = {r["Component"]: r for r in rows}
    assert running and by["Ollama – Remote GPU"]["Current status"] == "Running"
    assert by["Qwen3-VL 8B"]["Current status"] == "Available"
    assert by["Embedding model"]["Current status"] == "Available"
    assert "3 dimensions" in by["Embedding model"]["Details"]


def test_embedding_not_configured_is_not_faked(server):
    base, fake = server
    fake.routes = {"/api/tags": (200, {"models": []}, {})}
    rows, _ = inv.check_ollama(base, "qwen3-vl:8b-instruct", None)
    emb = next(r for r in rows if r["Component"] == "Embedding model")
    assert emb["Current status"] == "Not configured"


def test_model_missing_is_unavailable(server):
    base, fake = server
    fake.routes = {"/api/tags": (200, {"models": [{"name": "other"}]}, {})}
    rows, _ = inv.check_ollama(base, "qwen3-vl:8b-instruct", None)
    assert next(r for r in rows if r["Component"] == "Qwen3-VL 8B")["Current status"] == "Unavailable"


def test_ollama_down_reports_unresponsive():
    rows, running = inv.check_ollama(closed_url(), "m", "e")
    assert running is False
    assert next(r for r in rows if r["Component"] == "Ollama – Remote GPU")["Current status"] == "Unresponsive"


def test_rbac_enforced_vs_not_enforced(server):
    base, fake = server
    fake.routes = {"/api/v1/loans": (401, {}, {})}
    assert inv.check_rbac(base)["Current status"] == "Enforced"
    fake.routes = {"/api/v1/loans": (200, [], {})}
    assert inv.check_rbac(base)["Current status"] == "Not enforced"
    assert inv.check_rbac(closed_url())["Current status"] == "Not verified"


def test_session_rejects_invalid_bearer(server):
    base, fake = server
    fake.routes = {"/api/v1/me": (401, {}, {"WWW-Authenticate": "Bearer"})}
    assert inv.check_sessions(base)["Current status"] == "Enforced"
    fake.routes = {"/api/v1/me": (200, {}, {})}
    assert inv.check_sessions(base)["Current status"] == "Not enforced"


def test_api_health_and_storage_from_readiness(server):
    base, fake = server
    fake.routes = {"/health": (200, {}, {}),
                   "/ready": (200, {"checks": {"document_storage": "connected"}}, {})}
    rows, ok = inv.check_api(base)
    assert ok and [r["Current status"] for r in rows] == ["Healthy", "Connected"]


def test_https_not_configured_without_domain():
    assert inv.check_https(None)["Current status"] == "Not configured"


def test_https_unreachable_domain_is_not_healthy():
    assert inv.check_https("localhost")["Current status"] in {"Unresponsive", "Untrusted"}


def test_redis_not_configured_and_down():
    assert inv.check_redis(None)["Current status"] == "Not configured"
    assert inv.check_redis("redis://127.0.0.1:1/0")["Current status"] == "Unresponsive"


def test_clamav_ping_pong_and_closed():
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]

    def serve():
        c, _ = srv.accept()
        c.recv(64)
        c.sendall(b"PONG\0")
        c.close()
    threading.Thread(target=serve, daemon=True).start()
    assert inv.check_clamav("127.0.0.1", port)["Current status"] == "Running"
    srv.close()
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    free = s.getsockname()[1]
    s.close()
    assert inv.check_clamav("127.0.0.1", free)["Current status"] == "Not detected"



def test_disk_logs_backup_checks(tmp_path):
    d = inv.check_disk(tmp_path, min_free_gb=0.0)
    assert d["Current status"] == "Healthy"
    assert inv.check_disk(tmp_path, min_free_gb=10**9)["Current status"] == "Low"

    assert inv.check_logs(tmp_path / "nope")["Current status"] == "Not found"
    (tmp_path / "logs").mkdir()
    assert inv.check_logs(tmp_path / "logs")["Current status"] == "Stale"
    (tmp_path / "logs" / "a.log").write_text("x")
    assert inv.check_logs(tmp_path / "logs")["Current status"] == "Healthy"

    assert inv.check_backup(tmp_path / "missing")["Current status"] == "Not configured"
    bk = tmp_path / "bk"
    bk.mkdir()
    assert inv.check_backup(bk)["Current status"] == "No backups"


def test_backup_verification_detects_corruption(tmp_path):
    from scripts.backup_documents import backup
    src = tmp_path / "vault"
    src.mkdir()
    (src / "f.bin").write_bytes(b"data")
    root = tmp_path / "bk"
    root.mkdir()
    dest = backup([src], root)
    assert inv.check_backup(root)["Current status"] == "Healthy"
    next(dest.rglob("f.bin")).write_bytes(b"tampered")
    r = inv.check_backup(root)
    assert r["Current status"] == "Failed verification" and "1 file" in r["Details"]


def test_module_import_check_reports_loads():
    rows = inv.check_modules()
    assert len(rows) == 5 and all(r["Current status"] == "Loads" for r in rows)


def test_build_inventory_never_raises_and_covers_all_components(monkeypatch, tmp_path):
    monkeypatch.setattr(inv, "check_celery_worker", lambda root=None: inv.row("Backend infrastructure", "Celery worker", "Not verified", "stubbed"))
    dead = closed_url()
    cfg = {"ollama_url": dead, "ollama_model": "m", "embed_model": None, "qdrant_url": dead, "api_base": dead,
           "keycloak_url": dead, "redis_url": None, "db_status": "Connected", "db_detail": "3 tables",
           "tesseract": (True, "tesseract 5"), "host_processes": None, "container_names": None,
           "docker_version": None, "wsl_state": "", "https_domain": None, "storage_path": str(tmp_path),
           "project_root": str(tmp_path)}
    rows = inv.build_inventory(cfg)
    names = {r["Component"] for r in rows}
    for needed in ["Ollama – Remote GPU", "Qwen3-VL 8B", "Embedding model", "FastAPI", "PostgreSQL",
                   "Document storage", "Redis", "Celery worker", "Celery Beat", "Keycloak", "Role-based access",
                   "HTTPS certificates", "Session management", "Document ingestion", "Streamlit", "Docker", "WSL",
                   "Local storage / disk space", "Application logs", "Backup system", "Tesseract OCR", "ClamAV",
                   "Caddy"]:
        assert needed in names, needed
    assert not any(r["Current status"] == "Not verified" and r["Component"] in {"Qdrant", "Redis"} for r in rows)
    assert all(r["Current status"] for r in rows)


def test_exports_csv_and_json_are_safe():
    when = datetime(2026, 12, 21, 10, 0, tzinfo=timezone.utc)
    rows = [inv.row("c", "=HYPERLINK(\"x\")", "Running", "ok"), inv.row("c", "Redis", "Unresponsive", "down")]
    csv_text = inv.to_csv(rows, when)
    assert "'=HYPERLINK" in csv_text and csv_text.startswith("# HeronIDP component status")
    doc = json.loads(inv.to_json(rows, when))
    assert doc["summary"] == {"ok": 1, "problem": 1, "other": 0, "total": 2}
    assert len(doc["components"]) == 2 and doc["checked_at"].startswith("2026-12-21")


def test_summary_buckets():
    rows = [inv.row("c", "a", "Running", ""), inv.row("c", "b", "Unresponsive", ""),
            inv.row("c", "c", "Not configured", ""), inv.row("c", "d", "Not verified", "")]
    assert inv.summarise(rows) == {"ok": 1, "problem": 1, "other": 2, "total": 4}
