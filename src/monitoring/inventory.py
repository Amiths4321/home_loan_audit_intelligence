"""Live checks behind the HeronIDP monitoring page.

Every row comes from a probe that actually runs. A row is "Not configured" only when
the setting it depends on is absent, and "Not verified" only when a probe was
attempted and could not produce a result. Nothing is reported as running without
an answer from the component itself.

Output never includes tokens, passwords or connection strings: details carry status
codes, counts, timestamps and exception class names only.
"""
from __future__ import annotations

import csv
import importlib
import io
import json
import os
import shutil
import socket
import ssl
import subprocess
import time
from datetime import datetime, timedelta
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[2]

OK_STATUSES = {"Running", "Healthy", "Available", "Responding", "Connected", "Ready",
               "Enforced", "Loads", "Port open"}
PROBLEM_STATUSES = {"Unresponsive", "Not ready", "Not running", "Not detected", "Unavailable", "Degraded",
                    "Not enforced", "Import failed", "Low", "Stale", "Failed verification",
                    "No backups", "Expiring soon", "Untrusted", "Expired", "Not found"}
# Everything else (for example "Not configured" and "Not verified") is reported separately.

MODULES = [
    ("Document ingestion", "src.ingestion.document_ingestor"),
    ("Batch validation", "src.ingestion.batch_validator"),
    ("Audit rule engine", "src.audit_engine.rule_engine"),
    ("Workflow engine", "src.audit_workflow.lifecycle"),
    ("Case management", "src.findings.service"),
]


_DOTENV: dict | None = None


def env(name: str, default: str | None = None) -> str | None:
    """Process environment first, then the project's .env file (values are never printed)."""
    global _DOTENV
    value = os.environ.get(name)
    if value not in (None, ""):
        return value
    if _DOTENV is None:
        from dotenv import dotenv_values
        path = ROOT / ".env"
        _DOTENV = dotenv_values(path, encoding="utf-8-sig") if path.exists() else {}
    value = _DOTENV.get(name)
    return value if value not in (None, "") else default


def row(category: str, component: str, status: str, detail: str) -> dict:
    return {"Category": category, "Component": component, "Current status": status, "Details": detail}


def http_get(url: str, *, timeout=(1.5, 3), headers=None, method="get", **kw):
    """Return (response, error_text). Exactly one of them is None."""
    try:
        r = getattr(requests, method)(url, timeout=timeout, allow_redirects=False, headers=headers, **kw)
        return r, ""
    except requests.exceptions.Timeout:
        return None, "Request timed out"
    except requests.exceptions.ConnectionError:
        return None, "Connection unavailable"
    except Exception as exc:  # never include exception text
        return None, type(exc).__name__


def port_open(host: str, port: int, timeout: float = 1.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def command_output(command, timeout=5, cwd=None):
    try:
        r = subprocess.run(command, capture_output=True, text=True, timeout=timeout, cwd=cwd)
    except Exception:
        return None
    return r.stdout if r.returncode == 0 else None


# ---------------------------------------------------------------- AI services

def check_ollama(url: str, model: str, embed_model: str | None):
    rows = []
    resp, err = http_get(url + "/api/tags")
    running = resp is not None and 200 <= resp.status_code < 300
    names: list[str] = []
    if running:
        try:
            names = [str(m.get("name", "")) for m in resp.json().get("models", [])]
        except ValueError:
            pass
    rows.append(row("AI and knowledge services", "Ollama – Remote GPU",
                    "Running" if running else "Unresponsive",
                    f"HTTP {resp.status_code}" if resp is not None else err))
    model_ok = any(n == model or n.startswith(model + ":") for n in names)
    rows.append(row("AI and knowledge services", "Qwen3-VL 8B",
                    "Available" if model_ok else ("Unavailable" if running else "Unresponsive"),
                    f"{model} ({'listed by Ollama' if model_ok else 'not in Ollama model list'})"
                    if running else f"{model}: Ollama did not answer"))
    if not embed_model:
        rows.append(row("AI and knowledge services", "Embedding model", "Not configured",
                        "Set OLLAMA_EMBED_MODEL to the embedding model name to enable this check"))
    elif not running:
        rows.append(row("AI and knowledge services", "Embedding model", "Unresponsive",
                        "Ollama did not answer, so the embedding model was not tested"))
    else:
        er, eerr = http_get(url + "/api/embed", method="post", timeout=(1.5, 30),
                            json={"model": embed_model, "input": "health check"})
        if er is None:
            rows.append(row("AI and knowledge services", "Embedding model", "Unavailable", eerr))
        else:
            try:
                vectors = er.json().get("embeddings", [])
            except ValueError:
                vectors = []
            if er.status_code == 200 and vectors and vectors[0]:
                rows.append(row("AI and knowledge services", "Embedding model", "Available",
                                f"{embed_model}: {len(vectors[0])} dimensions returned"))
            else:
                rows.append(row("AI and knowledge services", "Embedding model", "Unavailable",
                                f"{embed_model}: HTTP {er.status_code}"))
    return rows, running


# ---------------------------------------------------------------- backend

def check_api(api_base: str):
    rows = []
    health, herr = http_get(api_base + "/health")
    ready, rerr = http_get(api_base + "/ready")
    healthy = health is not None and health.status_code == 200
    is_ready = ready is not None and ready.status_code == 200
    rows.append(row("Backend infrastructure", "FastAPI",
                    "Healthy" if healthy and is_ready else ("Not ready" if healthy else "Unresponsive"),
                    f"Health: {'HTTP ' + str(health.status_code) if health is not None else herr}; "
                    f"readiness: {'HTTP ' + str(ready.status_code) if ready is not None else rerr}"))
    storage = "Unresponsive"
    if is_ready:
        try:
            s = str(ready.json().get("checks", {}).get("document_storage", "")).lower()
            storage = "Connected" if s == "connected" else "Unresponsive"
        except ValueError:
            pass
    rows.append(row("Backend infrastructure", "Document storage",
                    storage if is_ready else "Not verified",
                    "Reported by the FastAPI readiness endpoint" if is_ready
                    else "Readiness endpoint did not answer"))
    return rows, healthy and is_ready


def check_redis(redis_url: str | None):
    if not redis_url:
        return row("Backend infrastructure", "Redis", "Not configured",
                   "Set PKCE_REDIS_URL to enable this check")
    try:
        import redis
        client = redis.Redis.from_url(redis_url, socket_connect_timeout=2, socket_timeout=2)
        if client.ping():
            return row("Backend infrastructure", "Redis", "Healthy", "Redis PING successful")
        return row("Backend infrastructure", "Redis", "Unresponsive", "Redis PING returned an unexpected result")
    except Exception as exc:
        return row("Backend infrastructure", "Redis", "Unresponsive", f"Redis check failed: {type(exc).__name__}")


def check_celery_worker(project_root: Path = ROOT):
    """Ask the running workers to answer a ping through the broker."""
    try:
        r = subprocess.run(
            ["python", "-m", "celery", "-A", "src.workers.celery_app:celery_app", "inspect", "ping", "--timeout", "3"],
            capture_output=True, text=True, timeout=25, cwd=str(project_root))
    except Exception:
        return row("Backend infrastructure", "Celery worker", "Not verified",
                   "Ping could not run (Celery command failed to start or timed out)")
    replies = (r.stdout or "").lower().count("pong")
    if replies:
        return row("Backend infrastructure", "Celery worker", "Running", f"{replies} worker(s) answered ping")
    if "no nodes replied" in (r.stdout + r.stderr).lower() or r.returncode != 0:
        return row("Backend infrastructure", "Celery worker", "Not running", "No worker answered ping")
    return row("Backend infrastructure", "Celery worker", "Not verified", "Ping gave an unexpected reply")


def check_celery_beat(host_processes: str | None, container_names: str | None):
    role = "beat"
    if host_processes and role in host_processes.lower():
        status, detail = "Running", "Windows process detected"
    elif container_names and role in container_names.lower():
        status, detail = "Running", "Running container detected"
    elif host_processes is not None and container_names is not None:
        status, detail = "Not running", "No process or container found"
    elif host_processes is not None:
        status, detail = "Not verified", "No Windows process; Docker did not answer"
    else:
        status, detail = "Not verified", "Process check unavailable"
    return row("Backend infrastructure", "Celery Beat", status, detail)


# ---------------------------------------------------------------- security

def check_keycloak(url: str):
    resp, err = http_get(url + "/")
    return row("Authentication and security", "Keycloak",
               "Responding" if resp is not None else "Unresponsive",
               f"HTTP {resp.status_code}" if resp is not None else err)


def check_rbac(api_base: str):
    resp, err = http_get(api_base + "/api/v1/loans")
    if resp is None:
        return row("Authentication and security", "Role-based access", "Not verified",
                   f"API did not answer: {err}")
    if resp.status_code in (401, 403):
        return row("Authentication and security", "Role-based access", "Enforced",
                   f"Unauthenticated request to a protected route returned HTTP {resp.status_code}")
    if resp.status_code == 200:
        return row("Authentication and security", "Role-based access", "Not enforced",
                   "Unauthenticated request to a protected route was accepted")
    return row("Authentication and security", "Role-based access", "Not verified",
               f"Unexpected HTTP {resp.status_code}")


def check_sessions(api_base: str):
    resp, err = http_get(api_base + "/api/v1/me", headers={"Authorization": "Bearer invalid.token.value"})
    if resp is None:
        return row("Authentication and security", "Session management", "Not verified",
                   f"API did not answer: {err}")
    if resp.status_code == 401 and "bearer" in resp.headers.get("WWW-Authenticate", "").lower():
        return row("Authentication and security", "Session management", "Enforced",
                   "Invalid bearer token rejected with HTTP 401; token lifetime not inspected")
    return row("Authentication and security", "Session management", "Not enforced",
               f"Invalid bearer token answered with HTTP {resp.status_code}")


def check_https(domain: str | None):
    if not domain:
        return row("Authentication and security", "HTTPS certificates", "Not configured",
                   "HERON_DOMAIN not set; local HTTP only. Set it to check the production certificate")
    try:
        ctx = ssl.create_default_context()
        with socket.create_connection((domain, 443), timeout=5) as raw, ctx.wrap_socket(raw, server_hostname=domain) as s:
            cert = s.getpeercert()
    except ssl.SSLCertVerificationError:
        return row("Authentication and security", "HTTPS certificates", "Untrusted",
                   f"Certificate for {domain} is not trusted or does not match")
    except Exception as exc:
        return row("Authentication and security", "HTTPS certificates", "Unresponsive",
                   f"TLS connection failed: {type(exc).__name__}")
    days = (ssl.cert_time_to_seconds(cert["notAfter"]) - time.time()) / 86400
    if days < 0:
        return row("Authentication and security", "HTTPS certificates", "Expired", "Certificate has expired")
    status = "Expiring soon" if days < 30 else "Healthy"
    return row("Authentication and security", "HTTPS certificates", status, f"Valid for {int(days)} more day(s)")


# ---------------------------------------------------------------- application modules

def check_modules():
    rows = []
    for component, module in MODULES:
        try:
            importlib.import_module(module)
            rows.append(row("HeronIDP application modules", component, "Loads",
                            "Module imports cleanly; functional tests are run separately"))
        except Exception as exc:
            rows.append(row("HeronIDP application modules", component, "Import failed", type(exc).__name__))
    return rows


# ---------------------------------------------------------------- infrastructure

def check_disk(path: Path, min_free_gb: float = 5.0):
    target = path if path.exists() else ROOT
    free_gb = shutil.disk_usage(target).free / 1024 ** 3
    status = "Healthy" if free_gb >= min_free_gb else "Low"
    return row("Windows deployment and infrastructure", "Local storage / disk space", status,
               f"{free_gb:.1f} GB free on the volume holding {target.name or target}")


def check_logs(logs_dir: Path = ROOT / "logs", max_age_hours: float = 24):
    if not logs_dir.is_dir():
        return row("Windows deployment and infrastructure", "Application logs", "Not found", f"{logs_dir.name} folder missing")
    files = [p for p in logs_dir.rglob("*") if p.is_file()]
    if not files:
        return row("Windows deployment and infrastructure", "Application logs", "Stale", "Log folder is empty")
    newest = max(p.stat().st_mtime for p in files)
    age_h = (time.time() - newest) / 3600
    status = "Healthy" if age_h <= max_age_hours else "Stale"
    return row("Windows deployment and infrastructure", "Application logs", status,
               f"{len(files)} file(s); newest written {age_h:.1f} h ago")


def check_backup(backup_root: Path | None = None):
    root = backup_root or Path(env("HERON_BACKUP_ROOT") or ROOT / "backups")
    if not root.is_dir():
        return row("Windows deployment and infrastructure", "Backup system", "Not configured",
                   "No backup folder found. Set HERON_BACKUP_ROOT or run a backup")
    dirs = sorted(root.glob("documents_*"))
    if not dirs:
        return row("Windows deployment and infrastructure", "Backup system", "No backups", "Backup folder has no document backups")
    latest = dirs[-1]
    try:
        from scripts.backup_documents import verify
        bad = verify(latest)
    except Exception as exc:
        return row("Windows deployment and infrastructure", "Backup system", "Failed verification",
                   f"Verification could not run: {type(exc).__name__}")
    if bad:
        return row("Windows deployment and infrastructure", "Backup system", "Failed verification",
                   f"{latest.name}: {bad} file(s) missing or changed")
    return row("Windows deployment and infrastructure", "Backup system", "Healthy",
               f"Latest backup {latest.name} verified against its manifest")


# ---------------------------------------------------------------- document processing and logging

def check_clamav(host: str, port: int):
    try:
        with socket.create_connection((host, port), timeout=2) as s:
            s.sendall(b"zPING\0")
            reply = s.recv(64)
    except OSError:
        return row("Document processing", "ClamAV", "Not detected", f"Port {port} not reachable")
    if b"PONG" in reply:
        return row("Document processing", "ClamAV", "Running", "clamd answered PING")
    return row("Document processing", "ClamAV", "Unresponsive", f"Port {port} open but no PONG")


def check_http_service(category: str, component: str, url: str):
    resp, _ = http_get(url)
    if resp is None:
        return row(category, component, "Not detected", "No HTTP answer")
    return row(category, component, "Running", f"HTTP {resp.status_code}")


def check_port_service(category: str, component: str, port: int):
    listening = port_open("127.0.0.1", port)
    return row(category, component, "Port open" if listening else "Not detected",
               f"Port {port} {'open' if listening else 'not reachable'}")


# ---------------------------------------------------------------- orchestration

def build_inventory(cfg: dict) -> list[dict]:
    """cfg keys: ollama_url, ollama_model, embed_model, api_base, keycloak_url,
    redis_url, db_status, db_detail, tesseract (ok, detail), host_processes, container_names,
    docker_version, wsl_state, https_domain, storage_path, project_root."""
    rows: list[dict] = []

    ollama_rows, _ = check_ollama(cfg["ollama_url"], cfg["ollama_model"], cfg.get("embed_model"))
    rows += ollama_rows

    api_rows, _ = check_api(cfg["api_base"])
    rows += [api_rows[0]]
    rows.append(row("Backend infrastructure", "PostgreSQL", cfg["db_status"], cfg["db_detail"]))
    rows.append(api_rows[1])
    rows.append(check_redis(cfg.get("redis_url")))
    rows.append(check_celery_worker(Path(cfg.get("project_root", ROOT))))
    rows.append(check_celery_beat(cfg.get("host_processes"), cfg.get("container_names")))

    rows.append(check_keycloak(cfg["keycloak_url"]))
    rows.append(check_rbac(cfg["api_base"]))
    rows.append(check_https(cfg.get("https_domain")))
    rows.append(check_sessions(cfg["api_base"]))

    rows += check_modules()

    rows.append(row("Windows deployment and infrastructure", "Streamlit", "Running",
                    "This HeronIDP monitoring page is currently being served"))
    docker = cfg.get("docker_version")
    rows.append(row("Windows deployment and infrastructure", "Docker",
                    "Healthy" if docker else "Unresponsive",
                    f"Docker Engine version {docker}" if docker else "Docker Engine did not respond"))
    wsl = cfg.get("wsl_state") or ""
    rows.append(row("Windows deployment and infrastructure", "WSL",
                    {"Running": "Running", "Stopped": "Not running"}.get(wsl, "Not verified"),
                    f"WslService: {wsl or 'check unavailable'}"))
    rows.append(check_disk(Path(cfg.get("storage_path") or ROOT / "data" / "vault")))
    rows.append(check_logs(Path(cfg.get("project_root", ROOT)) / "logs"))
    rows.append(check_backup())

    tess_ok, tess_detail = cfg.get("tesseract", (False, "not checked"))
    rows.append(row("Document processing", "Tesseract OCR", "Available" if tess_ok else "Unavailable", tess_detail))
    rows.append(check_clamav(env("CLAMD_HOST", "127.0.0.1"), int(env("CLAMD_PORT", "3310"))))

    rows.append(check_port_service("Authentication and security", "Caddy", 443))
    return rows


def summarise(rows: list[dict]) -> dict:
    ok = sum(r["Current status"] in OK_STATUSES for r in rows)
    problem = sum(r["Current status"] in PROBLEM_STATUSES for r in rows)
    return {"ok": ok, "problem": problem, "other": len(rows) - ok - problem, "total": len(rows)}


def _stamp(checked_at: datetime) -> str:
    return checked_at.astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")


def to_csv(rows: list[dict], checked_at: datetime) -> str:
    buf = io.StringIO()
    buf.write(f"# HeronIDP component status, checked {_stamp(checked_at)}\n")
    writer = csv.DictWriter(buf, fieldnames=["Category", "Component", "Current status", "Details"])
    writer.writeheader()
    for r in rows:
        # Neutralise spreadsheet formulas in any text cell.
        writer.writerow({k: (("'" + v) if isinstance(v, str) and v[:1] in "=+-@" else v) for k, v in r.items()})
    return buf.getvalue()


def to_json(rows: list[dict], checked_at: datetime) -> str:
    return json.dumps({"checked_at": checked_at.astimezone().isoformat(), "summary": summarise(rows), "components": rows},
                      indent=2)
