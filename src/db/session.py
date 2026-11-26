"""Database engine and request-scoped SQLAlchemy sessions."""
from functools import lru_cache

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session

from config.settings import get_settings


def _build_engine():
    url = get_settings().database_url
    kwargs = {"pool_pre_ping": True}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
    else:
        # Conservative defaults; tune against bank workload and PostgreSQL limits.
        kwargs.update({
            "pool_size": 5,
            "max_overflow": 10,
            "pool_recycle": 1800,
            "pool_timeout": 30,
        })
    return create_engine(url, **kwargs)


@lru_cache(maxsize=1)
def get_engine():
    return _build_engine()


@lru_cache(maxsize=1)
def get_session_factory():
    return sessionmaker(
        bind=get_engine(), autoflush=False, autocommit=False,
        expire_on_commit=False,
    )


def get_db():
    db: Session = get_session_factory()()
    try:
        yield db
    finally:
        db.close()
