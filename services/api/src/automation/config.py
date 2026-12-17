"""Environment-driven configuration.

Values are read on each call (not cached at import) so tests can monkeypatch the
environment and so a misconfigured deployment is reported rather than baked in.
Secrets are only ever read here and never logged or returned to the browser.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
DEFAULT_FRONTEND_ORIGINS = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:4173",
    "http://127.0.0.1:4173",
]

# Narrow, server-side allowlist of GitHub mutations the executor may perform.
# Anything else (closing, assigning, merging, lock, milestone, ...) is rejected
# before any HTTP call is made.
ALLOWED_ACTION_KINDS = frozenset({"add_label", "post_comment"})
PROHIBITED_ACTION_KINDS = frozenset(
    {"close_issue", "assign", "set_milestone", "lock", "merge", "delete_comment", "reopen_issue", "transfer_issue"}
)


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _int(name: str, default: int) -> int:
    raw = _env(name)
    try:
        return int(raw) if raw else default
    except ValueError:
        return default


def _list(name: str, default: list[str] | None = None) -> list[str]:
    raw = _env(name)
    if not raw:
        return list(default or [])
    return [item.strip().rstrip("/") for item in raw.split(",") if item.strip()]


@dataclass(frozen=True)
class MaintainerRule:
    login: str
    repositories: frozenset[str]  # {"*"} means every repository


@dataclass(frozen=True)
class Settings:
    frontend_origin: str | None
    cors_origins: list[str]
    allowed_maintainers: dict[str, MaintainerRule] = field(default_factory=dict)
    github_app_id: str | None = None
    github_private_key_path: str | None = None
    github_private_key: str | None = None
    github_webhook_secret: str | None = None
    github_client_id: str | None = None
    github_client_secret: str | None = None
    github_read_token_present: bool = False
    session_secret: str | None = None
    allowed_installations: frozenset[int] = frozenset()
    proposal_ttl_minutes: int = 60
    session_ttl_minutes: int = 480
    llm_api_key: str | None = None
    llm_base_url: str = "https://api.openai.com/v1"
    llm_model: str = "gpt-4o-mini"
    llm_timeout_s: int = 20
    llm_enabled: bool = False
    rate_limit_window_s: int = 60
    rate_limit_login: int = 10
    rate_limit_approval: int = 30
    rate_limit_webhook: int = 600
    dry_run_executor: bool = False
    env: str = "development"

    # ---- cookie / origin policy -------------------------------------------------
    @property
    def cookie_secure(self) -> bool:
        """"auto": Secure when the configured frontend origin is HTTPS."""
        raw = _env("COOKIE_SECURE").lower()
        if raw in ("1", "true", "yes"):
            return True
        if raw in ("0", "false", "no"):
            return False
        return any(o.startswith("https://") for o in self.cors_origins)

    @property
    def cookie_samesite(self) -> str:
        """Lax by default. `none` (required when the web app is on another site)
        needs Secure, so it is only honoured together with an HTTPS origin."""
        raw = _env("COOKIE_SAMESITE").lower()
        if raw in ("lax", "strict", "none"):
            if raw == "none" and not self.cookie_secure:
                return "lax"
            return raw
        return "lax"

    def origin_allowed(self, origin: str | None) -> bool:
        if not origin:
            return True  # server-to-server or same-origin requests carry no Origin header
        return origin.rstrip("/") in {o.rstrip("/") for o in self.cors_origins}

    def allows_login(self, login: str) -> bool:
        return login.lower() in self.allowed_maintainers

    def allows_repository(self, login: str, repository: str) -> bool:
        rule = self.allowed_maintainers.get(login.lower())
        if rule is None:
            return False
        return "*" in rule.repositories or repository.lower() in rule.repositories

    @property
    def github_app_configured(self) -> bool:
        return bool(self.github_app_id and (self.github_private_key_path or self.github_private_key))

    @property
    def oauth_configured(self) -> bool:
        return bool(self.github_client_id and self.github_client_secret)

    @property
    def webhook_configured(self) -> bool:
        return bool(self.github_webhook_secret)

    def capabilities(self) -> dict[str, bool]:
        """What is configured, without revealing any value."""
        return {
            "webhook_signature_verification": self.webhook_configured,
            "github_app_authentication": self.github_app_configured,
            "github_oauth_login": self.oauth_configured,
            "allowlist_login": bool(self.allowed_maintainers),
            "llm_assistance": self.llm_enabled,
            "session_secret_configured": bool(self.session_secret),
            # True when a database will actually be used: an explicit DATABASE_URL, or
            # the default SQLite file when its directory is writable. Reporting only
            # `bool(DATABASE_URL)` said "false" for a working local SQLite deployment.
            "persistent_database": _database_usable(),
            "read_only_pat": self.github_read_token_present,
            "dry_run_executor": self.dry_run_executor,
        }



def _database_usable() -> bool:
    """Can the approval data be stored right now?

    True if `DATABASE_URL` is set, or if the default local SQLite file is reachable
    (its directory exists or can be created). Never raises: a probe must not be able
    to break `/auth/me`.
    """
    if _env("DATABASE_URL"):
        return True
    try:
        from ..persistence import database

        path = database.DEFAULT_SQLITE_PATH
        path.parent.mkdir(parents=True, exist_ok=True)
        return os.access(path.parent, os.W_OK)
    except Exception:  # noqa: BLE001 - report "false" rather than failing the probe
        return False

def parse_maintainers(raw: str) -> dict[str, MaintainerRule]:
    """`alice,bob:frappe/erpnext,carol:frappe/erpnext;frappe/helpdesk`.

    A login with no suffix may approve actions on any repository; a suffixed one
    only on the listed repositories. GitHub logins are case-insensitive.
    """
    out: dict[str, MaintainerRule] = {}
    for chunk in (raw or "").replace(";", ",").split(","):
        item = chunk.strip()
        if not item:
            continue
        login, _, repos = item.partition(":")
        login = login.strip().lower()
        if not login:
            continue
        repo_set = frozenset(r.strip().lower() for r in repos.split("+") if r.strip()) if repos else frozenset({"*"})
        out[login] = MaintainerRule(login=login, repositories=repo_set or frozenset({"*"}))
    return out


def get_settings() -> Settings:
    frontend_origin = _env("FRONTEND_ORIGIN").rstrip("/") or None
    origins = _list("CORS_ORIGINS", DEFAULT_FRONTEND_ORIGINS)
    if frontend_origin and frontend_origin not in origins:
        origins = [*origins, frontend_origin]
    installations = frozenset(int(x) for x in _list("ALLOWED_INSTALLATIONS") if x.isdigit())
    llm_key = _env("LLM_API_KEY") or None
    return Settings(
        frontend_origin=frontend_origin,
        cors_origins=origins,
        allowed_maintainers=parse_maintainers(_env("ALLOWED_MAINTAINERS")),
        github_app_id=_env("GITHUB_APP_ID") or None,
        github_private_key_path=_env("GITHUB_PRIVATE_KEY_PATH") or None,
        github_private_key=os.environ.get("GITHUB_PRIVATE_KEY", "").replace("\\n", "\n").strip() or None,
        github_webhook_secret=_env("GITHUB_WEBHOOK_SECRET") or None,
        github_client_id=_env("GITHUB_CLIENT_ID") or None,
        github_client_secret=_env("GITHUB_CLIENT_SECRET") or None,
        github_read_token_present=bool(_env("GITHUB_TOKEN")),
        session_secret=_env("SESSION_SECRET") or None,
        allowed_installations=installations,
        proposal_ttl_minutes=max(1, _int("PROPOSAL_TTL_MINUTES", 60)),
        session_ttl_minutes=max(5, _int("SESSION_TTL_MINUTES", 480)),
        llm_api_key=llm_key,
        llm_base_url=(_env("LLM_BASE_URL") or "https://api.openai.com/v1").rstrip("/"),
        llm_model=_env("LLM_MODEL") or "gpt-4o-mini",
        llm_timeout_s=max(2, _int("LLM_TIMEOUT_S", 20)),
        llm_enabled=bool(llm_key) and _env("LLM_ENABLED", "1").lower() not in ("0", "false", "no"),
        rate_limit_window_s=max(10, _int("RATE_LIMIT_WINDOW_S", 60)),
        rate_limit_login=max(1, _int("RATE_LIMIT_LOGIN", 10)),
        rate_limit_approval=max(1, _int("RATE_LIMIT_APPROVAL", 30)),
        rate_limit_webhook=max(1, _int("RATE_LIMIT_WEBHOOK", 600)),
        dry_run_executor=_env("EXECUTOR_DRY_RUN", "").lower() in ("1", "true", "yes"),
        env=_env("APP_ENV", "development"),
    )
