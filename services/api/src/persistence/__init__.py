"""SQLAlchemy persistence for HawkEye's approval, automation and audit records.

SQLite is the default (local development and isolated tests); set `DATABASE_URL`
to a PostgreSQL URL in deployed environments. Nothing here is imported by the
read-only triage path, so a missing or unconfigured database never breaks
`POST /triage`, `/model` or the GitHub read endpoints.
"""

from . import models
from .database import (
    get_engine,
    get_sessionmaker,
    init_database,
    is_postgres,
    reset_for_tests,
    session_scope,
)

__all__ = [
    "models",
    "get_engine",
    "get_sessionmaker",
    "init_database",
    "is_postgres",
    "reset_for_tests",
    "session_scope",
]
