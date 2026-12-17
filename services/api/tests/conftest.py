"""Shared fixtures.

The automation tests each get an isolated SQLite database (a temp file, so WAL
and multiple sessions behave like production) and explicit environment
configuration; the read-only triage tests keep working without any of it.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src import main

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

AUTOMATION_ENV = {
    "ALLOWED_MAINTAINERS": "maintainer,release-mgr:frappe/erpnext",
    "GITHUB_WEBHOOK_SECRET": "test-webhook-secret",
    "SESSION_SECRET": "test-session-secret",
    "AUTH_DEV_LOGIN": "1",
    "FRONTEND_ORIGIN": "http://localhost:5173",
    "CORS_ORIGINS": "http://localhost:5173",
    "COOKIE_SECURE": "0",
    "COOKIE_SAMESITE": "lax",
    "LLM_API_KEY": "",
    "GITHUB_TOKEN": "",
    "EXECUTOR_DRY_RUN": "",
    "ALLOWED_INSTALLATIONS": "",
    "RATE_LIMIT_APPROVAL": "1000",
    "RATE_LIMIT_LOGIN": "1000",
    "RATE_LIMIT_WEBHOOK": "1000",
}


@pytest.fixture
def client():
    main.app.dependency_overrides[main.get_duplicate_index] = lambda: None
    yield TestClient(main.app)
    main.app.dependency_overrides.clear()


@pytest.fixture
def automation_env(tmp_path, monkeypatch):
    """Isolated database + configuration for one automation test."""
    from src.automation import api as automation_api
    from src.automation import ratelimit
    from src.persistence import database

    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'hawkeye-test.db'}")
    for key, value in AUTOMATION_ENV.items():
        monkeypatch.setenv(key, value)
    automation_api.reset_database_state()
    ratelimit.limiter.reset()
    database.init_database()
    yield
    automation_api.reset_database_state()
    for key in AUTOMATION_ENV:
        os.environ.pop(key, None)


@pytest.fixture
def automation_client(automation_env):
    """TestClient wired to the isolated database."""
    main.app.dependency_overrides[main.get_duplicate_index] = lambda: None
    yield TestClient(main.app)
    main.app.dependency_overrides.clear()


@pytest.fixture
def db(automation_env):
    from src.persistence import database

    with database.session_scope() as session:
        yield session
