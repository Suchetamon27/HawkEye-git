"""Small stdlib HTTP helper shared by the GitHub App, OAuth and LLM clients.

Kept separate from `github_read` (which stays a GET-only read client) so tests
can stub one function for every outbound request made by the automation layer.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any

TIMEOUT_S = 15
_urlopen = urllib.request.urlopen  # monkeypatch point for tests


class HttpError(Exception):
    def __init__(self, status: int, message: str, retry_after: int | None = None, body: Any = None):
        super().__init__(message)
        self.status = status
        self.message = message
        self.retry_after = retry_after
        self.body = body


def request_json(
    method: str,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    json_body: Any | None = None,
    timeout: int = TIMEOUT_S,
    allowed_methods: frozenset[str] = frozenset({"GET", "POST", "PATCH", "PUT", "DELETE"}),
) -> tuple[int, Any, dict[str, str]]:
    """Return (status, parsed JSON or None, response headers)."""
    method = method.upper()
    if method not in allowed_methods:
        raise HttpError(400, f"HTTP method {method} is not permitted here")
    data = None
    hdrs = {"Accept": "application/json", "User-Agent": "hawkeye-git" if "github" in url else "hawkeye-git-automation"}
    if headers:
        hdrs.update(headers)
    if json_body is not None:
        data = json.dumps(json_body).encode()
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with _urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8") or ""
            status = getattr(resp, "status", None) or resp.getcode()
            return int(status), _maybe_json(raw), {k.lower(): v for k, v in (resp.headers or {}).items()}
    except urllib.error.HTTPError as exc:
        body_text = ""
        try:
            body_text = exc.read().decode("utf-8", "replace")
        except Exception:  # noqa: BLE001 - a missing error body is not fatal
            pass
        h = {k.lower(): v for k, v in (exc.headers or {}).items()}
        retry = h.get("retry-after")
        message = _github_message(body_text) or f"HTTP {exc.code}"
        raise HttpError(exc.code, message, int(retry) if retry and retry.isdigit() else None, _maybe_json(body_text)) from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise HttpError(502, f"Could not reach the remote service: {getattr(exc, 'reason', exc)}") from None


def _maybe_json(raw: str) -> Any:
    if not raw.strip():
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return None


def _github_message(body: str) -> str | None:
    parsed = _maybe_json(body)
    if isinstance(parsed, dict):
        msg = parsed.get("message")
        if isinstance(msg, str) and msg:
            return msg[:300]
    return None
