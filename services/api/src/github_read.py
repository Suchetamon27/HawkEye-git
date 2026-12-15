"""Read-only GitHub REST client for public issues (stdlib only, GET requests only).

`GITHUB_TOKEN` is optional and read server-side; without it GitHub's anonymous
rate limit applies. Nothing here can label, comment, assign or close issues.
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

API = "https://api.github.com"
TIMEOUT_S = 10
MAX_REPO_ISSUES = 30
MAX_BODY_CHARS = 65_536
ISSUE_URL = re.compile(r"^https://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)/issues/([1-9]\d{0,9})/?(?:[?#].*)?$")
REPO = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")

_urlopen = urllib.request.urlopen


class GitHubError(Exception):
    def __init__(self, status: int, message: str, retry_after: int | None = None):
        super().__init__(message)
        self.status, self.message, self.retry_after = status, message, retry_after


def parse_issue_url(url: str) -> tuple[str, int]:
    m = ISSUE_URL.match((url or "").strip())
    if not m:
        raise GitHubError(422, "Expected a URL like https://github.com/owner/repo/issues/123.")
    return f"{m.group(1)}/{m.group(2)}".lower(), int(m.group(3))


def _get(path: str, params: dict[str, Any] | None = None) -> Any:
    url = API + path + ("?" + urllib.parse.urlencode(params) if params else "")
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "hawkeye-git"}
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with _urlopen(req, timeout=TIMEOUT_S) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise _map_http_error(exc) from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise GitHubError(502, f"Could not reach GitHub: {getattr(exc, 'reason', exc)}") from None


def _map_http_error(exc: urllib.error.HTTPError) -> GitHubError:
    h = {k.lower(): v for k, v in (exc.headers or {}).items()}
    if exc.code == 429 or (exc.code == 403 and (h.get("x-ratelimit-remaining") == "0" or "retry-after" in h)):
        retry = h.get("retry-after")
        if retry is None and h.get("x-ratelimit-reset", "").isdigit():
            retry = str(max(0, int(h["x-ratelimit-reset"]) - int(time.time())))
        return GitHubError(429, "GitHub rate limit reached. Try again later or set GITHUB_TOKEN on the server.", int(retry) if retry and retry.isdigit() else None)
    if exc.code in (404, 410):
        return GitHubError(404, "Not found on GitHub, or not public.")
    if exc.code == 422:
        return GitHubError(404, "Repository not found on GitHub, or not public.")
    if exc.code == 401:
        return GitHubError(502, "GitHub rejected the server's GITHUB_TOKEN.")
    if exc.code == 403:
        return GitHubError(403, "GitHub refused access to this resource.")
    return GitHubError(502, f"GitHub returned HTTP {exc.code}.")


def _repo_of(raw: dict[str, Any], fallback: str) -> str:
    """The issue's actual repository; GitHub follows transfers and renames with a redirect."""
    url = raw.get("repository_url") or ""
    prefix = API + "/repos/"
    return url[len(prefix):].lower() if url.startswith(prefix) and REPO.match(url[len(prefix):]) else fallback


def _issue(raw: dict[str, Any], repo: str) -> dict[str, Any]:
    body = raw.get("body") or ""
    repo = _repo_of(raw, repo)
    return {
        "repo": repo,
        "number": int(raw["number"]),
        "title": raw.get("title") or "",
        "body": body[:MAX_BODY_CHARS],
        "body_truncated": len(body) > MAX_BODY_CHARS,
        "html_url": raw.get("html_url") or f"https://github.com/{repo}/issues/{raw['number']}",
        "state": raw.get("state"),
        "created_at": raw.get("created_at"),
    }


def fetch_issue(repo: str, number: int) -> dict[str, Any]:
    raw = _get(f"/repos/{repo}/issues/{number}")
    if raw.get("pull_request") is not None:
        raise GitHubError(422, "That URL is a pull request, not an issue.")
    issue = _issue(raw, repo)
    # A server token may be able to read private repositories; only ever return public issues.
    # Anonymous requests can only see public repositories, so they skip the extra call.
    if os.environ.get("GITHUB_TOKEN", "").strip() and _get(f"/repos/{issue['repo']}").get("private", True):
        raise GitHubError(404, "Not found on GitHub, or not public.")
    return issue


def search_open_issues(repo: str, limit: int = 25) -> dict[str, Any]:
    """One Search API call: the newest open issues (never PRs, public repos only), at most MAX_REPO_ISSUES."""
    repo = repo.strip().lower()
    if not REPO.match(repo):
        raise GitHubError(422, "Expected a repository like owner/name.")
    limit = max(1, min(int(limit), MAX_REPO_ISSUES))
    data = _get("/search/issues", {"q": f"repo:{repo} is:issue is:open is:public", "sort": "created", "order": "desc", "per_page": limit})
    items = [_issue(r, repo) for r in data.get("items", []) if r.get("pull_request") is None][:limit]
    return {"repo": repo, "total_open": data.get("total_count"), "incomplete_results": bool(data.get("incomplete_results")), "items": items}
