import pytest

import heron_pg
from src.db.base import Base
import src.db.models  # noqa: F401  (register ORM tables, incl. audit_events)


def test_require_schema_fails_without_migration(pg_url):
    conn = heron_pg.connect(pg_url.replace("+psycopg", ""))
    with pytest.raises(RuntimeError, match="alembic upgrade head"):
        heron_pg.require_schema(conn)
    conn.close()


def test_apply_schema_is_idempotent_and_satisfies_require(pg_url, pg_engine):
    Base.metadata.create_all(pg_engine)  # what the Alembic baseline provides
    conn = heron_pg.connect(pg_url.replace("+psycopg", ""))
    heron_pg.apply_schema(conn)
    heron_pg.apply_schema(conn)
    heron_pg.require_schema(conn)
    conn.close()
