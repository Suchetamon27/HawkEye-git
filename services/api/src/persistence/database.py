"""Engine, session factory and schema lifecycle.

The database URL is read from `DATABASE_URL`. When it is unset the API uses a
local SQLite file (`services/api/.data/hawkeye.db`); tests pass `sqlite://` or
`sqlite:///:memory:` explicitly. URL shapes:

- `sqlite:///relative/path.db` or `sqlite:////absolute/path.db`
- `postgresql://user:pass@host:5432/dbname` (install `psycopg[binary]`)
"""

from __future__ import annotations

import logging
import os
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from .models import Base

LOGGER = logging.getLogger(__name__)

DEFAULT_SQLITE_PATH = Path(__file__).resolve().parents[2] / ".data" / "hawkeye.db"
_lock = threading.Lock()
_engine: Engine | None = None
_sessionmaker: sessionmaker[Session] | None = None

SQLITE_TIMEOUT_S = 15


def postgres_driver_available() -> bool:
    try:
        import psycopg  # noqa: F401

        return True
    except ImportError:
        return False


def configured_url() -> str:
    """The URL the API will use: `DATABASE_URL`, else a local SQLite file."""
    url = os.environ.get("DATABASE_URL", "").strip()
    if url:
        return url
    DEFAULT_SQLITE_PATH.parent.mkdir(parents=True, exist_ok=True)
    return f"sqlite:///{DEFAULT_SQLITE_PATH}"


def is_postgres(url: str) -> bool:
    return make_url(_normalise(url)).get_backend_name() == "postgresql"


def _normalise(url: str) -> str:
    # Render/Heroku hand out postgres:// which SQLAlchemy 2 no longer accepts.
    return "postgresql://" + url[len("postgres://") :] if url.startswith("postgres://") else url


def _build_engine(url: str) -> Engine:
    url = _normalise(url)
    parsed = make_url(url)
    kwargs: dict[str, object] = {"future": True}
    if parsed.get_backend_name() == "sqlite":
        kwargs["connect_args"] = {"check_same_thread": False, "timeout": SQLITE_TIMEOUT_S}
        in_memory = parsed.database in (None, "", ":memory:")
        if in_memory:
            kwargs["poolclass"] = StaticPool
    else:
        kwargs["pool_pre_ping"] = True
    engine = create_engine(url, **kwargs)
    if parsed.get_backend_name() == "sqlite":
        event.listen(engine, "connect", _sqlite_pragmas)
    return engine


def _sqlite_pragmas(dbapi_connection, _record) -> None:
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA foreign_keys=ON")
        # WAL keeps the single worker readable while a request writes.
        cursor.execute("PRAGMA journal_mode=WAL")
    finally:
        cursor.close()


def get_engine() -> Engine:
    global _engine, _sessionmaker
    with _lock:
        if _engine is None:
            _engine = _build_engine(configured_url())
            _sessionmaker = sessionmaker(bind=_engine, expire_on_commit=False, future=True)
        return _engine


def get_sessionmaker() -> sessionmaker[Session]:
    get_engine()
    assert _sessionmaker is not None
    return _sessionmaker


def init_database() -> Engine:
    """Create tables if they are missing. Alembic owns schema changes; this keeps
    a fresh local SQLite file and isolated in-memory tests usable."""
    engine = get_engine()
    Base.metadata.create_all(engine)
    return engine


def reset_for_tests(url: str | None = None) -> Engine:
    """Drop cached engine/sessionmaker so a test can point at its own database."""
    global _engine, _sessionmaker
    with _lock:
        if _engine is not None:
            _engine.dispose()
        _engine = None
        _sessionmaker = None
        if url is not None:
            os.environ["DATABASE_URL"] = url
    return get_engine()


@contextmanager
def session_scope(session_factory: sessionmaker[Session] | None = None) -> Iterator[Session]:
    """Transactional scope: commit on success, roll back on error."""
    factory = session_factory or get_sessionmaker()
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
