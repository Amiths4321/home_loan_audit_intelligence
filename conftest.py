"""Shared PostgreSQL test fixtures (no SQLite anywhere).

Each test that asks for ``pg_url`` / ``pg_engine`` gets its own throwaway
database, created from the server in TEST_DATABASE_URL (falls back to
DATABASE_URL from the environment or .env) and dropped afterwards. The role
needs CREATEDB. Tests are skipped when no server is reachable.
"""

import os
import uuid
from pathlib import Path

import psycopg
import pytest
from psycopg import sql
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url


def _admin_url() -> str | None:
    url = os.environ.get("TEST_DATABASE_URL") or os.environ.get("DATABASE_URL")
    if not url:
        env_file = Path(__file__).parent / ".env"
        if env_file.exists():
            from dotenv import dotenv_values

            url = dotenv_values(env_file, encoding="utf-8-sig").get("DATABASE_URL")
    return url


@pytest.fixture
def pg_url():
    admin = _admin_url()
    if not admin:
        pytest.skip("TEST_DATABASE_URL/DATABASE_URL not set")
    base = make_url(admin).set(drivername="postgresql+psycopg")
    name = f"heron_test_{uuid.uuid4().hex[:12]}"
    libpq_admin = base.set(drivername="postgresql").render_as_string(
        hide_password=False
    )
    try:
        admin_conn = psycopg.connect(libpq_admin, autocommit=True, connect_timeout=3)
    except psycopg.OperationalError as exc:
        pytest.skip(f"PostgreSQL not reachable: {exc}")
    with admin_conn:
        admin_conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    url = base.set(database=name).render_as_string(hide_password=False)
    try:
        yield url
    finally:
        with psycopg.connect(libpq_admin, autocommit=True) as c:
            c.execute(
                sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(
                    sql.Identifier(name)
                )
            )


@pytest.fixture
def pg_engine(pg_url):
    engine = create_engine(pg_url)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture(scope="module")
def migrated_pg_url():
    """One throwaway database per test module, fully migrated with `alembic upgrade head`
    (so triggers, constraints and grants are the real ones). Dropped afterwards."""
    import subprocess
    import sys

    admin = _admin_url()
    if not admin:
        pytest.skip("TEST_DATABASE_URL/DATABASE_URL not set")
    base = make_url(admin).set(drivername="postgresql+psycopg")
    name = f"heron_test_{uuid.uuid4().hex[:12]}"
    libpq_admin = base.set(drivername="postgresql").render_as_string(hide_password=False)
    try:
        admin_conn = psycopg.connect(libpq_admin, autocommit=True, connect_timeout=3)
    except psycopg.OperationalError as exc:
        pytest.skip(f"PostgreSQL not reachable: {exc}")
    with admin_conn:
        admin_conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    url = base.set(database=name).render_as_string(hide_password=False)
    try:
        env = {**os.environ, "DATABASE_URL": url, "PYTHONDONTWRITEBYTECODE": "1"}
        done = subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"],
                              cwd=Path(__file__).parent, env=env, capture_output=True, text=True, timeout=300)
        assert done.returncode == 0, done.stderr[-1500:]
        yield url
    finally:
        with psycopg.connect(libpq_admin, autocommit=True) as c:
            c.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))
