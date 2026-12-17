"""The bearer fallback carries the same session and the same CSRF requirement."""

from __future__ import annotations

from .automation_conftest import issue_payload, post_webhook


def test_bearer_session_works_without_cookies_but_still_needs_csrf(automation_client, automation_env):
    token = login_response = automation_client.post("/auth/login", json={"login": "maintainer"}, headers={"Origin": "http://localhost:5173"}).json()
    session_token, csrf = token["session_token"], token["csrf_token"]
    assert session_token and csrf

    # Drop the cookie jar: what a browser with third-party cookies blocked would send.
    automation_client.cookies.clear()
    automation_client.headers.update({"Authorization": f"Bearer {session_token}"})
    try:
        me = automation_client.get("/auth/me").json()
        assert me["authenticated"] is True and me["login"] == "maintainer"
        post_webhook(automation_client, issue_payload(), delivery="d-bearer")
        proposal = automation_client.get("/approvals").json()["items"][0]
        no_csrf = automation_client.post(
            f"/approvals/{proposal['id']}/reject", json={"note": "x"}, headers={"Origin": "http://localhost:5173"}
        )
        assert no_csrf.status_code == 403 and no_csrf.headers["x-error-code"] == "csrf_failed"
        ok = automation_client.post(
            f"/approvals/{proposal['id']}/reject",
            json={"note": "x"},
            headers={"Origin": "http://localhost:5173", "X-CSRF-Token": csrf},
        )
        assert ok.status_code == 200 and ok.json()["state"] == "REJECTED"
    finally:
        automation_client.headers.pop("Authorization", None)


def test_an_invalid_bearer_token_is_rejected(automation_client, automation_env):
    automation_client.cookies.clear()
    automation_client.headers.update({"Authorization": "Bearer not.a-real-session"})
    try:
        r = automation_client.get("/dashboard/summary")
        assert r.status_code == 401
        assert automation_client.get("/auth/me").json()["authenticated"] is False
    finally:
        automation_client.headers.pop("Authorization", None)
