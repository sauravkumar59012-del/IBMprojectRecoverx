"""
RECOVERX — pytest fixtures shared across all tests.

Uses an in-memory SQLite database and a temporary directory for all test runs.
No test modifies the real filesystem outside of tmp_path.
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.db.session import Base, get_db
from app.main import create_app


# ── In-memory database per test session ──────────────────────────────────────

@pytest.fixture(scope="session")
def engine():
    """Create a fresh in-memory SQLite engine for the test session."""
    eng = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
    )

    # Enable foreign keys and WAL for the in-memory engine
    @event.listens_for(eng, "connect")
    def _set_pragmas(dbapi_conn, _rec):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    # Import all ORM models to register with Base.metadata
    import app.models.orm  # noqa: F401

    Base.metadata.create_all(bind=eng)
    return eng


@pytest.fixture(scope="function")
def db(engine):
    """
    Provide a database session that rolls back after each test.
    This keeps tests isolated without re-creating the schema every time.
    """
    connection = engine.connect()
    transaction = connection.begin()
    SessionLocal = sessionmaker(bind=connection, autocommit=False, autoflush=False)
    session = SessionLocal()

    yield session

    session.close()
    transaction.rollback()
    connection.close()


# ── FastAPI test client ───────────────────────────────────────────────────────

@pytest.fixture(scope="function")
def client(db, tmp_path, monkeypatch):
    """
    FastAPI TestClient with:
    - DB session overridden to use the test transaction session.
    - RECOVERX_DATA_DIR pointing to a temp directory.
    - Settings cache cleared so env vars are re-read.
    """
    data_dir = tmp_path / "recoverx_data"
    data_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setenv("RECOVERX_DATA_DIR", str(data_dir))
    monkeypatch.setenv("RECOVERX_DATABASE_URL", "sqlite:///:memory:")

    # Clear the lru_cache so Settings picks up the new env vars
    from app.config import get_settings
    get_settings.cache_clear()

    # Clear the DB engine singleton so create_app doesn't re-use a stale one
    import app.db.session as db_session_module
    db_session_module._engine = None
    db_session_module._SessionLocal = None

    app_instance = create_app()

    def _override_get_db():
        try:
            yield db
        finally:
            pass

    app_instance.dependency_overrides[get_db] = _override_get_db

    with TestClient(app_instance, raise_server_exceptions=True) as c:
        yield c

    # Restore module-level singletons and cache
    get_settings.cache_clear()
    db_session_module._engine = None
    db_session_module._SessionLocal = None


# ── Filesystem helpers ────────────────────────────────────────────────────────

@pytest.fixture()
def demo_source_dir(tmp_path: Path) -> Path:
    """Create a temporary source directory with test files."""
    src = tmp_path / "source"
    src.mkdir()
    (src / "file_a.txt").write_text("hello world", encoding="utf-8")
    (src / "file_b.txt").write_text("second file", encoding="utf-8")
    subdir = src / "subdir"
    subdir.mkdir()
    (subdir / "nested.txt").write_text("nested content", encoding="utf-8")
    return src
