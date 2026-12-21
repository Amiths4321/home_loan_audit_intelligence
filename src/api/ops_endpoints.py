"""Liveness, readiness and metrics endpoints.

/health/live   process is serving HTTP (no dependencies; safe for restart probes)
/health/ready  database, schema version, document storage and job broker
/metrics       Prometheus text format; counts only, never borrower data.
               Disabled (404) unless METRICS_TOKEN is set; then needs
               "Authorization: Bearer <token>".
Responses never include exception text, hostnames, paths or credentials.
"""
from __future__ import annotations

import hmac
import os
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import JSONResponse, PlainTextResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from src.db.session import get_db
from src.storage.backend import get_storage_backend

router = APIRouter()
_ROOT = Path(__file__).resolve().parents[2]


@lru_cache(maxsize=1)
def expected_schema_head() -> str | None:
    try:
        from alembic.config import Config
        from alembic.script import ScriptDirectory

        cfg = Config(str(_ROOT / "alembic.ini"))
        cfg.set_main_option("script_location", str(_ROOT / "migrations"))
        return ScriptDirectory.from_config(cfg).get_current_head()
    except Exception:
        return None


def check_schema(db: Session) -> str:
    head = expected_schema_head()
    if head is None:
        return "unknown"
    try:
        current = db.execute(text("SELECT version_num FROM alembic_version")).scalar()
    except Exception:
        db.rollback()
        return "missing"
    return "current" if current == head else "outdated"


def check_broker() -> str:
    url = os.environ.get("CELERY_BROKER_URL", "")
    if not url:
        return "not_configured"
    try:
        import redis

        redis.Redis.from_url(url, socket_connect_timeout=2, socket_timeout=2).ping()
        return "connected"
    except Exception:
        return "unreachable"


@router.get("/health/live", tags=["System"])
def live():
    return {"status": "alive", "service": "HeronIDP-API"}


@router.get("/health/ready", tags=["System"])
def ready(db: Session = Depends(get_db), storage=Depends(get_storage_backend)):
    checks: dict[str, str] = {"configuration": "loaded"}
    try:
        db.execute(text("SELECT 1"))
        checks["database"] = "connected"
    except Exception:
        db.rollback()
        checks["database"] = "unreachable"
    checks["schema"] = check_schema(db) if checks["database"] == "connected" else "unknown"
    try:
        checks["document_storage"] = "connected" if storage.health_check() else "unavailable"
    except Exception:
        checks["document_storage"] = "unavailable"
    checks["job_broker"] = check_broker()
    healthy = (
        checks["database"] == "connected"
        and checks["schema"] == "current"
        and checks["document_storage"] == "connected"
        and checks["job_broker"] in {"connected", "not_configured"}
    )
    return JSONResponse({"status": "ready" if healthy else "not_ready", "checks": checks},
                        status_code=200 if healthy else 503)


def _metric(lines: list[str], name: str, help_: str, value, labels: dict | None = None, kind="gauge"):
    if not any(l.startswith(f"# TYPE {name} ") for l in lines):
        lines += [f"# HELP {name} {help_}", f"# TYPE {name} {kind}"]
    lab = "{" + ",".join(f'{k}="{v}"' for k, v in (labels or {}).items()) + "}" if labels else ""
    lines.append(f"{name}{lab} {value}")


@router.get("/metrics", tags=["System"], include_in_schema=False)
def metrics(db: Session = Depends(get_db), authorization: str = Header(default="")):
    token = os.environ.get("METRICS_TOKEN", "")
    if not token:
        raise HTTPException(status_code=404)
    supplied = authorization[7:] if authorization.lower().startswith("bearer ") else ""
    if not hmac.compare_digest(supplied.encode(), token.encode()):
        raise HTTPException(status_code=401, detail="Unauthorized")
    lines: list[str] = []
    _metric(lines, "heronidp_up", "API process is up", 1)
    try:
        for status, n in db.execute(text("SELECT status, count(*) FROM background_jobs GROUP BY status")):
            _metric(lines, "heronidp_background_jobs", "Background jobs by status", n, {"status": str(status).lower()})
        dead = db.execute(text("SELECT count(*) FROM background_jobs WHERE dead_letter_at IS NOT NULL")).scalar()
        _metric(lines, "heronidp_background_jobs_dead_letter", "Dead-lettered jobs", dead)
        unpub = db.execute(text("SELECT count(*) FROM job_outbox WHERE published_at IS NULL")).scalar()
        _metric(lines, "heronidp_outbox_unpublished", "Outbox messages not yet published", unpub)
        age = db.execute(text("SELECT COALESCE(EXTRACT(EPOCH FROM now() - min(created_at)), 0) "
                              "FROM background_jobs WHERE status = 'QUEUED'")).scalar()
        _metric(lines, "heronidp_oldest_queued_job_age_seconds", "Age of the oldest queued job", round(float(age), 1))
        denied = db.execute(text("SELECT count(*) FROM audit_events WHERE outcome <> 'SUCCESS' AND outcome <> 'success' "
                                 "AND created_at > now() - interval '1 hour'")).scalar()
        _metric(lines, "heronidp_audit_non_success_last_hour", "Non-success audit events in the last hour", denied)
        _metric(lines, "heronidp_database_up", "Database reachable", 1)
    except Exception:
        db.rollback()
        _metric(lines, "heronidp_database_up", "Database reachable", 0)
    return PlainTextResponse("\n".join(lines) + "\n", media_type="text/plain; version=0.0.4")
