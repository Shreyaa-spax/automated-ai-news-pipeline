"""Lazy, opt-in PostgreSQL engine and session management."""

from __future__ import annotations

import os
from contextlib import contextmanager
from threading import RLock
from typing import Iterator

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine, URL, make_url
from sqlalchemy.exc import ArgumentError
from sqlalchemy.orm import Session, sessionmaker

__all__ = [
    "DatabaseConfigurationError",
    "get_database_url",
    "get_engine",
    "get_session_factory",
    "session_scope",
    "dispose_engine",
]

_lock = RLock()
_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


class DatabaseConfigurationError(RuntimeError):
    """Raised when PostgreSQL access cannot be configured."""


def get_database_url() -> URL:
    """Read and validate DATABASE_URL without loading the driver."""
    raw_url = os.environ.get("DATABASE_URL", "").strip()
    if not raw_url:
        raise DatabaseConfigurationError("DATABASE_URL is required for PostgreSQL access.")

    try:
        url = make_url(raw_url)
    except (ArgumentError, ValueError):
        url = None
    if url is None or url.drivername != "postgresql+psycopg":
        raise DatabaseConfigurationError("DATABASE_URL must be a valid postgresql+psycopg URL.")

    return url


def _build_engine() -> Engine:
    url = get_database_url()
    echo = os.environ.get("DB_ECHO", "false").strip().lower()
    if echo not in {"true", "false", "1", "0", "yes", "no"}:
        raise DatabaseConfigurationError("DB_ECHO must be one of true, false, 1, 0, yes, or no.")
    return _create_postgresql_engine(url, echo in {"true", "1", "yes"})


def _create_postgresql_engine(url: URL, echo: bool) -> Engine:
    try:
        return create_engine(url, echo=echo, hide_parameters=True, pool_pre_ping=True, pool_recycle=1800)
    except ImportError:
        message = "PostgreSQL access requires a working Psycopg 3 installation."
    except (ArgumentError, ValueError, TypeError):
        message = "DATABASE_URL contains invalid PostgreSQL connection options."
    raise DatabaseConfigurationError(message)


def get_engine() -> Engine:
    """Return the shared engine without checking out a database connection."""
    global _engine
    with _lock:
        if _engine is None:
            _engine = _build_engine()
        return _engine


def get_session_factory() -> sessionmaker[Session]:
    """Return the shared session factory, bound to the current engine."""
    global _session_factory
    with _lock:
        if _session_factory is None:
            _session_factory = sessionmaker(bind=get_engine(), expire_on_commit=False)
        return _session_factory


@contextmanager
def session_scope() -> Iterator[Session]:
    """Commit on success, roll back on failure, and always close the session."""
    session = get_session_factory()()
    try:
        yield session
        session.commit()
    except BaseException:
        session.rollback()
        raise
    finally:
        session.close()


def dispose_engine() -> None:
    """Clear both caches and dispose of the previous engine's pool."""
    global _engine, _session_factory
    with _lock:
        engine = _engine
        _engine = None
        _session_factory = None
        if engine is not None:
            engine.dispose()
