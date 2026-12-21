
"""Database engine and request-scoped SQLAlchemy sessions."""

from functools import lru_cache

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session

from config.settings import get_settings


@lru_cache
def _build_engine():
    settings = get_settings()
    url = settings.database_url
    if url.startswith("postgresql://"):  # SQLAlchemy would pick psycopg2
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    kwargs = {
        "pool_pre_ping": True,
        "pool_size": settings.database_pool_size,
        "max_overflow": settings.database_max_overflow,
        "pool_timeout": settings.database_pool_timeout_seconds,
        "connect_args": {
            "connect_timeout": settings.database_connect_timeout_seconds
        },
    }

    return create_engine(url, **kwargs)


@lru_cache
def get_session_factory():
    return sessionmaker(
        bind=_build_engine(),
        autocommit=False,
        autoflush=False,
        expire_on_commit=False,
    )


def get_db():
    db: Session = get_session_factory()()
    try:
        yield db
    finally:
        db.close()


def get_engine():
    return _build_engine()


engine = _build_engine()
SessionLocal = get_session_factory()
