"""GitHub App authentication and the separate, authenticated write client.

`github_read.py` stays the read-only, GET-only client used by the analyzer and
the queue. Everything that can change GitHub state lives here and is reachable
only through the approval executor:

* `app_jwt()`      - short-lived RS256 JWT signed with the App private key.
* `installation_token()` - installation access token, cached in process memory
  for its lifetime and never written to the database or to disk.
* `GitHubAppClient` - label/comment writes, label listing and issue re-reads.

Nothing in this module decides *whether* a write should happen.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from typing import Any

import jwt
from sqlalchemy.orm import Session

from ..persistence.models import Repository
from ..persistence.time_utils import utcnow
from . import config
from .http_client import HttpError, request_json

LOGGER = logging.getLogger(__name__)
API = "https://api.github.com"
ACCEPT = "application/vnd.github+json"
API_VERSION = "2022-11-28"
JWT_TTL_S = 540  # GitHub's maximum is 600s; leave room for clock skew
TOKEN_REFRESH_MARGIN_S = 300


class GitHubAppError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


@dataclass
class CachedToken:
    token: str
    expires_at: float


_token_lock = threading.Lock()
_token_cache: dict[int, CachedToken] = {}


def _private_key() -> str:
    settings = config.get_settings()
    if settings.github_private_key:
        return settings.github_private_key
    if settings.github_private_key_path:
        try:
            with open(settings.github_private_key_path, "r", encoding="utf-8") as fh:
                return fh.read()
        except OSError as exc:
            raise GitHubAppError(500, f"GitHub App private key could not be read: {exc}") from None
    raise GitHubAppError(500, "GitHub App is not configured: set GITHUB_APP_ID and GITHUB_PRIVATE_KEY_PATH (or GITHUB_PRIVATE_KEY)")


def app_jwt(now: int | None = None) -> str:
    """RS256 JWT identifying the App itself (used only for /app/* endpoints)."""
    settings = config.get_settings()
    if not settings.github_app_id:
        raise GitHubAppError(500, "GITHUB_APP_ID is not configured")
    issued = int(now if now is not None else time.time())
    payload = {"iat": issued - 60, "exp": issued + JWT_TTL_S, "iss": str(settings.github_app_id)}
    try:
        return jwt.encode(payload, _private_key(), algorithm="RS256")
    except Exception as exc:  # noqa: BLE001 - surface a clean configuration error
        raise GitHubAppError(500, f"Could not sign the GitHub App JWT: {exc}") from None


def installation_token(installation_id: int, session: Session | None = None, *, force_refresh: bool = False) -> str:
    """Installation access token, cached in memory and (optionally) encrypted in the DB."""
    if not installation_id:
        raise GitHubAppError(422, "installation_id is required")
    settings = config.get_settings()
    if settings.allowed_installations and installation_id not in settings.allowed_installations:
        raise GitHubAppError(403, "This GitHub App installation is not in ALLOWED_INSTALLATIONS")
    now = time.time()
    with _token_lock:
        cached = _token_cache.get(installation_id)
        if cached and not force_refresh and cached.expires_at - now > TOKEN_REFRESH_MARGIN_S:
            return cached.token
    status, body, _ = request_json(
        "POST",
        f"{API}/app/installations/{installation_id}/access_tokens",
        headers={"Authorization": f"Bearer {app_jwt()}", "Accept": ACCEPT, "X-GitHub-Api-Version": API_VERSION},
    )
    if status not in (200, 201) or not isinstance(body, dict) or "token" not in body:
        raise GitHubAppError(502, f"GitHub did not issue an installation token (HTTP {status})")
    token = str(body["token"])
    expires = _parse_github_time(body.get("expires_at")) or (now + 3300)
    with _token_lock:
        _token_cache[installation_id] = CachedToken(token, expires)
    return token


def clear_token_cache() -> None:
    with _token_lock:
        _token_cache.clear()


def _parse_github_time(value: Any) -> float | None:
    if not isinstance(value, str):
        return None
    try:
        from datetime import datetime

        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


class GitHubAppClient:
    """Authenticated write client. Only the four allowlisted operations exist."""

    def __init__(self, installation_id: int, session: Session | None = None, *, token: str | None = None):
        self.installation_id = installation_id
        self._session = session
        self._token = token

    def _token_value(self, force_refresh: bool = False) -> str:
        if self._token and not force_refresh:
            return self._token
        self._token = installation_token(self.installation_id, self._session, force_refresh=force_refresh)
        return self._token

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token_value()}", "Accept": ACCEPT, "X-GitHub-Api-Version": API_VERSION}

    # ---- reads -----------------------------------------------------------------
    def get_issue(self, repo: str, number: int) -> dict[str, Any]:
        status, body, _ = request_json("GET", f"{API}/repos/{repo}/issues/{number}", headers=self._headers())
        if status != 200 or not isinstance(body, dict):
            raise GitHubAppError(status if status >= 400 else 502, f"GitHub returned HTTP {status} for {repo}#{number}")
        return body

    def list_labels(self, repo: str) -> list[dict[str, Any]]:
        status, body, _ = request_json("GET", f"{API}/repos/{repo}/labels?per_page=100", headers=self._headers())
        if status != 200 or not isinstance(body, list):
            raise GitHubAppError(status if status >= 400 else 502, f"GitHub returned HTTP {status} listing labels for {repo}")
        return body

    # ---- the only permitted writes ---------------------------------------------
    def add_label(self, repo: str, number: int, label: str) -> dict[str, Any]:
        status, body, _ = request_json(
            "POST",
            f"{API}/repos/{repo}/issues/{number}/labels",
            headers=self._headers(),
            json_body={"labels": [label]},
        )
        if status not in (200, 201):
            raise GitHubAppError(status, f"GitHub refused to add label {label!r} (HTTP {status})")
        return {"status": status, "body": body, "object_url": f"https://github.com/{repo}/issues/{number}"}

    def post_comment(self, repo: str, number: int, body_text: str) -> dict[str, Any]:
        status, body, _ = request_json(
            "POST",
            f"{API}/repos/{repo}/issues/{number}/comments",
            headers=self._headers(),
            json_body={"body": body_text},
        )
        if status not in (200, 201):
            raise GitHubAppError(status, f"GitHub refused to post the comment (HTTP {status})")
        url = body.get("html_url") if isinstance(body, dict) else None
        return {"status": status, "body": body, "object_url": url}

    # Explicitly absent on purpose: closing, assigning, locking, merging.
    def _forbidden(self, *_args: Any, **_kwargs: Any) -> None:  # pragma: no cover - documentation of intent
        raise GitHubAppError(405, "This operation is not permitted by the HawkEye action allowlist")


def installation_for_repository(session: Session, repository: str) -> int | None:
    row = session.query(Repository).filter(Repository.full_name == repository.lower()).first()
    return row.installation_id if row else None


def now_epoch() -> int:
    return int(utcnow().timestamp())


def map_http_error(exc: HttpError) -> GitHubAppError:
    if exc.status in (401, 403):
        return GitHubAppError(exc.status, f"GitHub rejected the installation token: {exc.message}")
    if exc.status == 404:
        return GitHubAppError(404, "The issue or repository is not visible to this GitHub App installation")
    if exc.status == 429:
        return GitHubAppError(429, "GitHub rate limit reached while executing the approved action")
    return GitHubAppError(exc.status if exc.status >= 400 else 502, exc.message)
