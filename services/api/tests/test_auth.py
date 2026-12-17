"""Maintainer authentication, allowlist enforcement, CSRF and origin checks."""

from __future__ import annotations

import time

import pytest

from src.automation import auth, config
from src.automation.http_client import HttpError

from .automation_conftest import issue_payload, post_webhook


def login(client, login_name: str = "maintainer"):
    r = client.post("/auth/login", json={"login": login_name}, headers={"Origin": "http://localhost:5173"})
    assert r.status_code == 200, r.text
    return r.json()


def test_auth_me_is_anonymous_before_login(automation_client, automation_env):
    j = automation_client.get("/auth/me").json()
    assert j["authenticated"] is False
    assert j["capabilities"]["webhook_signature_verification"] is True
    assert "csrf_token" not in j


def test_dev_login_requires_explicit_env_flag(automation_client, automation_env, monkeypatch):
    monkeypatch.delenv("AUTH_DEV_LOGIN", raising=False)
    r = automation_client.post("/auth/login", json={"login": "maintainer"}, headers={"Origin": "http://localhost:5173"})
    assert r.status_code == 400
    assert r.headers["x-error-code"] == "dev_login_disabled"


def test_login_is_refused_for_a_login_outside_the_allowlist(automation_client, automation_env):
    r = automation_client.post("/auth/login", json={"login": "stranger"}, headers={"Origin": "http://localhost:5173"})
    assert r.status_code == 403
    assert r.headers["x-error-code"] == "not_a_maintainer"


def test_session_cookie_is_httponly_and_carries_a_csrf_token(automation_client, automation_env):
    r = automation_client.post("/auth/login", json={"login": "maintainer"}, headers={"Origin": "http://localhost:5173"})
    cookie = r.headers["set-cookie"]
    assert "hawkeye_session=" in cookie and "HttpOnly" in cookie and "SameSite=lax" in cookie.lower().replace("samesite=lax", "SameSite=lax")
    me = r.json()
    assert me["authenticated"] and me["login"] == "maintainer" and len(me["csrf_token"]) > 20
    assert automation_client.get("/auth/me").json()["login"] == "maintainer"


def test_secure_cookie_flag_follows_the_https_origin(automation_client, automation_env, monkeypatch):
    monkeypatch.setenv("CORS_ORIGINS", "https://hawkeye.vercel.app")
    monkeypatch.delenv("COOKIE_SECURE", raising=False)
    monkeypatch.delenv("COOKIE_SAMESITE", raising=False)
    r = automation_client.post("/auth/login", json={"login": "maintainer"}, headers={"Origin": "https://hawkeye.vercel.app"})
    assert "secure" in r.headers["set-cookie"].lower()


def test_tampered_or_expired_session_cookie_is_rejected(automation_env):
    session = auth.create_session(login="maintainer")
    cookie = auth.encode_session(session)
    assert auth.decode_session(cookie).login == "maintainer"
    with pytest.raises(auth.AuthError) as tampered:
        auth.decode_session(cookie[:-2] + "xx")
    assert tampered.value.code == "bad_signature"
    expired = auth.create_session(login="maintainer", now=int(time.time()) - 100_000)
    with pytest.raises(auth.AuthError) as exc:
        auth.decode_session(auth.encode_session(expired))
    assert exc.value.code == "expired"


def test_removing_a_maintainer_revokes_an_existing_session_immediately(automation_client, automation_env, monkeypatch):
    login(automation_client)
    assert automation_client.get("/dashboard/summary").status_code == 200
    monkeypatch.setenv("ALLOWED_MAINTAINERS", "someone-else")
    r = automation_client.get("/dashboard/summary")
    assert r.status_code == 403 and r.headers["x-error-code"] == "not_a_maintainer"


def test_repository_scoped_maintainer_cannot_read_other_repositories(automation_client, automation_env, db):
    from src.automation import processor
    from src.persistence import database
    from src.persistence.models import Issue, Repository, TriageRun

    login(automation_client, "release-mgr")  # only allowed on frappe/erpnext
    post_webhook(automation_client, issue_payload(repo="frappe/erpnext", number=1), delivery="d-erpnext")
    with database.session_scope() as session:
        from src.automation.api import _triage_runner
        from src.automation.webhook import handle_delivery

        # A second repository with a pending proposal, created without the allowlist check.
        payload = issue_payload(repo="frappe/helpdesk", number=2)
        import json

        from src.automation import webhook as wh

        body = json.dumps(payload).encode()
        outcome = handle_delivery(session, body=body, headers={"X-GitHub-Event": "issues", "X-GitHub-Delivery": "d-helpdesk", "X-Hub-Signature-256": wh.sign(body, "test-webhook-secret")}, payload=payload)
        processor.process_issue_event(session, outcome.delivery, payload, triage_runner=_triage_runner())
    r = automation_client.get("/approvals")
    items = r.json()["items"]
    assert [i["issue"]["repository"] for i in items] == ["frappe/erpnext"]
    assert db.query(Repository).count() == 2 and db.query(TriageRun).count() == 2 and db.query(Issue).count() == 2

    other_id = items[0]["id"] + 1
    detail = automation_client.get(f"/approvals/{other_id}")
    assert detail.status_code == 403 and detail.headers["x-error-code"] == "repository_not_allowlisted"


def test_protected_endpoints_require_a_session(automation_client, automation_env):
    for method, path in [
        ("get", "/dashboard/summary"),
        ("get", "/approvals"),
        ("get", "/activity"),
        ("get", "/queue"),
        ("post", "/approvals/1/approve"),
    ]:
        r = getattr(automation_client, method)(path, headers={"Origin": "http://localhost:5173"})
        assert r.status_code == 401, (method, path, r.status_code)


def test_state_changing_requests_require_the_csrf_token(automation_client, automation_env):
    me = login(automation_client)
    post_webhook(automation_client, issue_payload(), delivery="d-csrf")
    proposal = automation_client.get("/approvals").json()["items"][0]
    action_id = proposal["actions"][0]["id"]

    no_token = automation_client.post(
        f"/approvals/{proposal['id']}/approve", json={"action_ids": [action_id]}, headers={"Origin": "http://localhost:5173"}
    )
    assert no_token.status_code == 403 and no_token.headers["x-error-code"] == "csrf_failed"

    wrong_token = automation_client.post(
        f"/approvals/{proposal['id']}/approve",
        json={"action_ids": [action_id]},
        headers={"Origin": "http://localhost:5173", "X-CSRF-Token": "not-the-token"},
    )
    assert wrong_token.status_code == 403

    ok = automation_client.post(
        f"/approvals/{proposal['id']}/approve",
        json={"action_ids": [action_id]},
        headers={"Origin": "http://localhost:5173", "X-CSRF-Token": me["csrf_token"]},
    )
    assert ok.status_code == 200 and ok.json()["state"] == "APPROVED"


def test_requests_from_a_foreign_origin_are_rejected(automation_client, automation_env):
    me = login(automation_client)
    post_webhook(automation_client, issue_payload(), delivery="d-origin")
    proposal = automation_client.get("/approvals").json()["items"][0]
    r = automation_client.post(
        f"/approvals/{proposal['id']}/reject",
        json={"note": "no"},
        headers={"Origin": "https://evil.example", "X-CSRF-Token": me["csrf_token"]},
    )
    assert r.status_code == 403 and r.headers["x-error-code"] == "origin_not_allowed"


def test_logout_clears_the_session(automation_client, automation_env):
    me = login(automation_client)
    r = automation_client.post("/auth/logout", headers={"Origin": "http://localhost:5173", "X-CSRF-Token": me["csrf_token"]})
    assert r.status_code == 200
    assert automation_client.get("/auth/me").json()["authenticated"] is False


def test_oauth_login_flow_with_a_mocked_github(automation_client, automation_env, monkeypatch):
    from src.automation import auth as auth_module

    monkeypatch.setenv("GITHUB_CLIENT_ID", "cid")
    monkeypatch.setenv("GITHUB_CLIENT_SECRET", "csecret")
    auth_module.build_login_url(state="s", redirect_uri="http://localhost:8000/auth/github/callback")  # configured now
    started = automation_client.get("/auth/github/authorize")
    assert started.status_code == 200
    state = started.json()["state"]
    assert started.json()["authorize_url"].startswith("https://github.com/login/oauth/authorize?client_id=cid")
    assert state in started.headers["set-cookie"]

    monkeypatch.setattr(auth_module, "exchange_code_for_identity", lambda code, redirect_uri: {"login": "maintainer", "name": "Maintainer", "avatar_url": None, "github_id": 7})
    callback = automation_client.get("/auth/github/callback", params={"code": "abc", "state": state}, follow_redirects=False)
    assert callback.status_code == 302
    assert "hawkeye_session=" in callback.headers["set-cookie"]
    me = automation_client.get("/auth/me").json()
    assert me["authenticated"] and me["login"] == "maintainer" and me["via"] == "oauth"


def test_oauth_callback_rejects_a_mismatched_state(automation_client, automation_env, monkeypatch):
    monkeypatch.setenv("GITHUB_CLIENT_ID", "cid")
    monkeypatch.setenv("GITHUB_CLIENT_SECRET", "csecret")
    automation_client.get("/auth/github/authorize")
    r = automation_client.get("/auth/github/callback", params={"code": "abc", "state": "wrong"}, follow_redirects=False)
    assert r.status_code == 400 and r.headers["x-error-code"] == "oauth_state_mismatch"


def test_oauth_exchange_failure_is_reported_not_bypassed(automation_env, monkeypatch):
    monkeypatch.setenv("GITHUB_CLIENT_ID", "cid")
    monkeypatch.setenv("GITHUB_CLIENT_SECRET", "csecret")

    def boom(*_a, **_k):
        raise HttpError(401, "bad code")

    from src.automation import auth as auth_module

    monkeypatch.setattr(auth_module, "request_json", boom)
    with pytest.raises(auth.AuthError) as exc:
        auth.exchange_code_for_identity("abc", redirect_uri="http://localhost:8000/auth/github/callback")
    assert exc.value.code == "oauth_exchange_failed"


def test_rate_limit_blocks_repeated_login_attempts(automation_client, automation_env, monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_LOGIN", "3")
    codes = [
        automation_client.post("/auth/login", json={"login": "stranger"}, headers={"Origin": "http://localhost:5173"}).status_code
        for _ in range(5)
    ]
    assert codes[:3] == [403, 403, 403] and codes[3] == 429


def test_capabilities_report_a_usable_database_and_no_secrets(client, monkeypatch):
    """`persistent_database` reflects whether storage will actually work, not just
    whether DATABASE_URL happens to be set (SQLite default is a usable database)."""
    monkeypatch.delenv("DATABASE_URL", raising=False)
    caps = config.get_settings().capabilities()
    assert caps["persistent_database"] is True  # default SQLite file
    monkeypatch.setenv("DATABASE_URL", "sqlite:////tmp/whatever.db")
    assert config.get_settings().capabilities()["persistent_database"] is True
    # A probe must never leak a value: every capability is a plain bool.
    assert all(isinstance(v, bool) for v in caps.values())
