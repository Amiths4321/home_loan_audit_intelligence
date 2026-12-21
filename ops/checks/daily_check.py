import os
import shutil
from pathlib import Path
import tempfile
import time
from urllib.request import Request, urlopen
import uuid
import psycopg
from sqlalchemy import func, select
from config.settings import get_settings
from src.db.models import AuditEvent, LoanDocument
from src.db.session import get_session_factory
from src.storage.backend import get_storage_backend

req_id = f"req-daily-{uuid.uuid4().hex[:8]}"
req = Request("http://127.0.0.1:8001/health", headers={"X-Request-ID": req_id})
with urlopen(req, timeout=5) as resp:
    body = resp.read().decode("utf-8")
    echoed = resp.headers.get("X-Request-ID")
    print(f"[DAILY] /health status={resp.status} body={body} x-request-id={echoed}")

s = get_settings()
t0 = time.perf_counter()
with psycopg.connect(s.database_url.replace("+psycopg", "")) as conn:
    with conn.cursor() as cur:
        cur.execute("SELECT 1")
        cur.fetchone()
        cur.execute("SELECT count(*), state FROM pg_stat_activity WHERE datname = current_database() GROUP BY state")
        states = cur.fetchall()
ping_ms = round((time.perf_counter() - t0) * 1000, 2)

SessionLocal = get_session_factory()
with SessionLocal() as db:
    quarantined = db.scalar(select(func.count()).select_from(LoanDocument).where(LoanDocument.ingestion_status == "QUARANTINED")) or 0
    non_success = db.scalar(select(func.count()).select_from(AuditEvent).where(AuditEvent.outcome != "SUCCESS")) or 0

storage = get_storage_backend()
storage_healthy = storage.health_check()
storage_root = getattr(storage.backend, "root", Path(tempfile.gettempdir()))
usage = shutil.disk_usage(storage_root)
free_gb = round(usage.free / (1024 ** 3), 2)
print(
    f"[DAILY] db_ping_ms={ping_ms} states={states} "
    f"quarantined_docs={quarantined} non_success_audit={non_success} "
    f"storage_backend={type(storage.backend).__name__} "
    f"storage_healthy={storage_healthy} local_spool_free_gb={free_gb}"
)
