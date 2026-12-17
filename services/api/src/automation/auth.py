"""Maintainer authentication: GitHub OAuth (preferred) or an allowlisted dev login.

Threat model and controls (see docs/SECURITY_MODEL.md):

* The session is a signed, HttpOnly, SameSite=Lax cookie (Secure when the
  configured frontend origin is HTTPS). It carries the GitHub login only.
* Every state-changing request must present the CSRF token from that session in
  `X-CSRF-Token` and an allowed `Origin` header. A browser button alone can never
  authorise a GitHub write.
* Every request re-checks the allowlist, so removing someone from
  `ALLOWED_MAINTAINERS` revokes them immediately.
* OAuth access tokens are used once to read the GitHub identity and discarded:
  they are never stored or forwarded to the browser.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import secrets
import time
from dataclasses import dataclass
from typing import Any

from . import config
from .http_client import HttpError, request_json

LOGGER = logging.getLogger(__name__)
COOKIE_NAME = "hawkeye_session"
CSRF_HEADER = "X-CSRF-Token"
OAUTH_AUTHORIZE = "https://github.com/login/oauth/authorize"
OAUTH_TOKEN = "https://github.com/login/oauth/access_token"
GITHUB_USER = "https://api.github.com/user"


class AuthError(Exception):
    def __init__(self, status: int, message: str, code: str = "unauthorized"):
        super().__init__(message)
        self.status = status
        self.message = message
        self.code = code


@dataclass
class Session:
    login: str
    name: str | None
    avatar_url: str | None
    issued_at: int
    expires_at: int
    csrf: str
    via: str = "oauth"
    github_id: int | None = None
    extra: dict[str, Any] | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "login": self.login,
            "name": self.name,
            "avatar_url": self.avatar_url,
            "issued_at": self.issued_at,
            "expires_at": self.expires_at,
            "csrf": self.csrf,
            "via": self.via,
            "github_id": self.github_id,
            "extra": self.extra or {},
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Session":
        return cls(
            login=str(data["login"]),
            name=data.get("name"),
            avatar_url=data.get("avatar_url"),
            issued_at=int(data["issued_at"]),
            expires_at=int(data["expires_at"]),
            csrf=str(data["csrf"]),
            via=str(data.get("via", "oauth")),
            github_id=data.get("github_id"),
            extra=data.get("extra") or {},
        )


def session_secret() -> str:
    settings = config.get_settings()
    if settings.session_secret:
        return settings.session_secret
    raise AuthError(500, "SESSION_SECRET is not configured; maintainer login is disabled", "not_configured")


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def new_csrf() -> str:
    return secrets.token_urlsafe(24)


def create_session(
    *,
    login: str,
    name: str | None = None,
    avatar_url: str | None = None,
    github_id: int | None = None,
    via: str = "oauth",
    now: int | None = None,
) -> Session:
    settings = config.get_settings()
    issued = int(now if now is not None else time.time())
    return Session(
        login=login.lower(),
        name=name,
        avatar_url=avatar_url,
        issued_at=issued,
        expires_at=issued + settings.session_ttl_minutes * 60,
        csrf=new_csrf(),
        via=via,
        github_id=github_id,
    )


def encode_session(session: Session) -> str:
    payload = _b64(json.dumps(session.as_dict(), separators=(",", ":")).encode())
    sig = hmac.new(session_secret().encode(), payload.encode(), hashlib.sha256).digest()
    return f"{payload}.{_b64(sig)}"


def decode_session(cookie: str | None, *, now: int | None = None) -> Session:
    if not cookie or "." not in cookie:
        raise AuthError(401, "Not signed in", "no_session")
    payload, _, sig = cookie.partition(".")
    expected = hmac.new(session_secret().encode(), payload.encode(), hashlib.sha256).digest()
    try:
        given = _unb64(sig)
    except Exception:  # noqa: BLE001
        raise AuthError(401, "Session cookie is malformed", "bad_session") from None
    if not hmac.compare_digest(expected, given):
        raise AuthError(401, "Session cookie signature is invalid", "bad_signature")
    try:
        data = json.loads(_unb64(payload))
    except Exception:  # noqa: BLE001
        raise AuthError(401, "Session cookie is malformed", "bad_session") from None
    session = Session.from_dict(data)
    current = int(now if now is not None else time.time())
    if session.expires_at <= current:
        raise AuthError(401, "Session expired; sign in again", "expired")
    return session


def require_maintainer(cookie: str | None, *, repository: str | None = None, now: int | None = None) -> Session:
    """The single server-side gate for every protected endpoint."""
    session = decode_session(cookie, now=now)
    settings = config.get_settings()
    if not settings.allows_login(session.login):
        raise AuthError(403, f"{session.login} is not in ALLOWED_MAINTAINERS", "not_a_maintainer")
    if repository and not settings.allows_repository(session.login, repository):
        raise AuthError(403, f"{session.login} may not act on {repository}", "repository_not_allowlisted")
    return session


def check_csrf(session: Session, header_value: str | None) -> None:
    if not header_value or not hmac.compare_digest(session.csrf, header_value.strip()):
        raise AuthError(403, "Missing or invalid CSRF token", "csrf_failed")


def check_origin(origin: str | None, referer: str | None = None) -> None:
    settings = config.get_settings()
    candidate = origin or (referer.split("/", 3)[0] + "//" + referer.split("/", 3)[2] if referer and "//" in referer else None)
    if candidate and not settings.origin_allowed(candidate):
        raise AuthError(403, f"Origin {candidate} is not allowed", "origin_not_allowed")


# ---- OAuth ---------------------------------------------------------------------

def oauth_configured() -> bool:
    return config.get_settings().oauth_configured


def build_login_url(*, state: str, redirect_uri: str) -> str:
    settings = config.get_settings()
    if not settings.oauth_configured:
        raise AuthError(503, "GitHub OAuth is not configured on this server (GITHUB_CLIENT_ID / GITHUB_CLIENT_SECRET)", "oauth_not_configured")
    from urllib.parse import urlencode

    params = {"client_id": settings.github_client_id, "redirect_uri": redirect_uri, "scope": "read:user", "state": state, "allow_signup": "false"}
    return f"{OAUTH_AUTHORIZE}?{urlencode(params)}"


def exchange_code_for_identity(code: str, *, redirect_uri: str) -> dict[str, Any]:
    """Exchange the OAuth code, read /user, and forget the access token."""
    settings = config.get_settings()
    if not settings.oauth_configured:
        raise AuthError(503, "GitHub OAuth is not configured on this server", "oauth_not_configured")
    try:
        status, body, _ = request_json(
            "POST",
            OAUTH_TOKEN,
            headers={"Accept": "application/json"},
            json_body={
                "client_id": settings.github_client_id,
                "client_secret": settings.github_client_secret,
                "code": code,
                "redirect_uri": redirect_uri,
            },
        )
    except HttpError as exc:
        raise AuthError(502, f"GitHub OAuth token exchange failed: {exc.message}", "oauth_exchange_failed") from None
    if status != 200 or not isinstance(body, dict) or not body.get("access_token"):
        detail = body.get("error_description") if isinstance(body, dict) else None
        raise AuthError(401, f"GitHub rejected the OAuth code: {detail or 'no access token'}", "oauth_rejected")
    access_token = str(body["access_token"])
    try:
        status, user, _ = request_json(
            "GET",
            GITHUB_USER,
            headers={"Authorization": f"Bearer {access_token}", "Accept": "application/vnd.github+json"},
        )
    except HttpError as exc:
        raise AuthError(502, f"Could not read the GitHub identity: {exc.message}", "identity_failed") from None
    finally:
        access_token = ""  # noqa: F841 - the token is deliberately dropped here
    if status != 200 or not isinstance(user, dict) or not user.get("login"):
        raise AuthError(401, "GitHub did not return a user for this OAuth token", "identity_failed")
    return {"login": str(user["login"]).lower(), "name": user.get("name"), "avatar_url": user.get("avatar_url"), "github_id": user.get("id")}


def dev_login_allowed() -> bool:
    import os

    return os.environ.get("AUTH_DEV_LOGIN", "").strip().lower() in ("1", "true", "yes")


def dev_login(login: str) -> Session:
    """Local-only login for development and the offline demo. Never enable in production."""
    if not dev_login_allowed():
        raise AuthError(403, "Password-less dev login is disabled (set AUTH_DEV_LOGIN=1 for local use only)", "dev_login_disabled")
    settings = config.get_settings()
    clean = (login or "").strip().lower()
    if not settings.allows_login(clean):
        raise AuthError(403, f"{clean or 'that login'} is not in ALLOWED_MAINTAINERS", "not_a_maintainer")
    return create_session(login=clean, name=f"{clean} (dev login)", via="dev")
