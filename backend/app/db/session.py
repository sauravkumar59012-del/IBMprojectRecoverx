"""
RECOVERX — SQLAlchemy engine and session factory.

Uses SQLite with WAL journal mode for safe concurrent reads.
Session lifecycle is managed per-request via FastAPI's dependency injection.
"""
from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings


def _get_engine():
    settings = get_settings()
    connect_args = {}
    if settings.recoverx_database_url.startswith("sqlite"):
        connect_args = {"check_same_thread": False}

    engine = create_engine(
        settings.recoverx_database_url,
        connect_args=connect_args,
        # Echo SQL only in debug mode — never in production to avoid leaking paths
        echo=False,
    )

    # Enable WAL mode for SQLite to allow concurrent reads alongside writes.
    if settings.recoverx_database_url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _set_sqlite_pragma(dbapi_conn, _connection_record):
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return engine


# Module-level singletons — created lazily on first import of this module.
_engine = None
_SessionLocal = None


def get_engine():
    global _engine  # noqa: PLW0603
    if _engine is None:
        _engine = _get_engine()
    return _engine


def get_session_factory():
    global _SessionLocal  # noqa: PLW0603
    if _SessionLocal is None:
        _SessionLocal = sessionmaker(
            bind=get_engine(),
            autocommit=False,
            autoflush=False,
            expire_on_commit=False,
        )
    return _SessionLocal


class Base(DeclarativeBase):
    """Shared declarative base for all ORM models."""


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency: yields a database session and closes it afterwards."""
    session_local = get_session_factory()
    db = session_local()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def background_db_session(request_db: Session) -> Generator[Session, None, None]:
    """
    Yield a database session safe for use in a FastAPI BackgroundTask.

    In production (file-backed SQLite), opens a fresh Session so the background
    worker never uses the closed request-scoped session across threads.
    In tests using an in-memory SQLite session override, reuses the shared
    test transaction session so TestClient assertions observe uncommitted work.
    """
    bind = request_db.get_bind()
    engine = getattr(bind, "engine", bind)
    if (
        engine is not None
        and getattr(engine.url, "drivername", "") == "sqlite"
        and getattr(engine.url, "database", "") == ":memory:"
    ):
        yield request_db
        return

    session_local = get_session_factory()
    bg_db = session_local()
    try:
        yield bg_db
    finally:
        bg_db.close()
