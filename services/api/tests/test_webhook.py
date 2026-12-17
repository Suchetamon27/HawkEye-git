"""Webhook signature verification, delivery dedupe and event filtering."""

from __future__ import annotations

import json

import pytest

from src.automation import webhook
from src.persistence.models import WebhookDelivery

from .automation_conftest import issue_payload, post_webhook


def test_valid_signature_is_processed_and_a_bad_one_is_rejected(automation_client, automation_env, db):
    payload = issue_payload()
    body = json.dumps(payload).encode()
    good = post_webhook(automation_client, payload, delivery="d-good")
    assert good.status_code == 200, good.text
    assert good.json()["status"] == "processed"

    tampered = post_webhook(automation_client, payload, delivery="d-bad", signature=webhook.sign(body + b" ", "test-webhook-secret"))
    assert tampered.status_code == 401
    assert tampered.json()["detail"] == "signature_mismatch"

    rows = {r.delivery_id: r for r in db.query(WebhookDelivery).all()}
    assert rows["d-good"].signature_verified is True and rows["d-good"].status == "processed"
    assert rows["d-bad"].signature_verified is False and rows["d-bad"].status == "rejected"


def test_missing_signature_header_is_rejected_without_processing(automation_client, automation_env, db):
    payload = issue_payload()
    body = json.dumps(payload).encode()
    r = automation_client.post(
        "/webhooks/github",
        content=body,
        headers={"X-GitHub-Event": "issues", "X-GitHub-Delivery": "d-nosig", "Content-Type": "application/json"},
    )
    assert r.status_code == 401
    assert r.json()["detail"] == "missing_signature_header"
    # The rejected delivery is recorded for audit, with signature_verified=False,
    # and no issue/triage row is created.
    rows = db.query(WebhookDelivery).all()
    assert len(rows) == 1 and rows[0].status == "rejected" and rows[0].signature_verified is False
    from src.persistence.models import TriageRun

    assert db.query(TriageRun).count() == 0


def test_webhook_secret_not_configured_rejects_everything(automation_client, automation_env, monkeypatch):
    monkeypatch.delenv("GITHUB_WEBHOOK_SECRET", raising=False)
    r = post_webhook(automation_client, issue_payload(), delivery="d-no-secret")
    assert r.status_code == 401
    assert r.json()["detail"] == "webhook_secret_not_configured"


def test_duplicate_delivery_id_is_processed_exactly_once(automation_client, automation_env, db):
    payload = issue_payload()
    first = post_webhook(automation_client, payload, delivery="d-dupe")
    second = post_webhook(automation_client, payload, delivery="d-dupe")
    assert first.status_code == 200 and first.json()["status"] == "processed"
    assert second.status_code == 200 and second.json()["status"] == "duplicate"
    assert db.query(WebhookDelivery).filter(WebhookDelivery.delivery_id == "d-dupe").count() == 1
    # The triage run is created once, not twice.
    from src.persistence.models import TriageRun

    assert db.query(TriageRun).count() == 1


def test_pull_request_events_are_ignored(automation_client, automation_env, db):
    payload = issue_payload(pull_request=True)
    pr_event = post_webhook(automation_client, payload, delivery="d-pr", event="pull_request")
    assert pr_event.status_code == 202
    assert pr_event.json()["detail"] == "event_ignored"

    issue_with_pr = post_webhook(automation_client, payload, delivery="d-pr-issue", event="issues")
    assert issue_with_pr.status_code == 202
    assert issue_with_pr.json()["detail"] == "pull_request_ignored"

    from src.persistence.models import TriageRun

    assert db.query(TriageRun).count() == 0
    statuses = {r.delivery_id: r.status for r in db.query(WebhookDelivery).all()}
    assert statuses == {"d-pr": "ignored", "d-pr-issue": "ignored"}


@pytest.mark.parametrize("action", ["closed", "labeled", "assigned", "deleted"])
def test_unsupported_issue_actions_are_ignored(automation_client, automation_env, action):
    r = post_webhook(automation_client, issue_payload(action=action), delivery=f"d-{action}")
    assert r.status_code == 202 and r.json()["detail"] == "action_ignored"


@pytest.mark.parametrize("action", ["opened", "edited", "reopened"])
def test_opened_edited_reopened_are_processed(automation_client, automation_env, action):
    r = post_webhook(automation_client, issue_payload(action=action), delivery=f"d-{action}")
    assert r.status_code == 200 and r.json()["status"] == "processed"


def test_private_repository_events_are_ignored(automation_client, automation_env, db):
    r = post_webhook(automation_client, issue_payload(private=True), delivery="d-private")
    assert r.status_code == 200 and r.json()["status"] == "ignored"
    assert r.json()["reason"] == "private_repository"


def test_installation_not_in_allowlist_is_rejected(automation_client, automation_env, monkeypatch):
    monkeypatch.setenv("ALLOWED_INSTALLATIONS", "999")
    r = post_webhook(automation_client, issue_payload(), delivery="d-install")
    assert r.status_code == 200 and r.json()["status"] == "rejected"


def test_malformed_json_body_with_valid_signature_is_ignored(automation_client, automation_env):
    body = b"not json at all"
    headers = {
        "X-GitHub-Event": "issues",
        "X-GitHub-Delivery": "d-malformed",
        "Content-Type": "application/json",
        "X-Hub-Signature-256": webhook.sign(body, "test-webhook-secret"),
    }
    r = automation_client.post("/webhooks/github", content=body, headers=headers)
    assert r.status_code == 202 and r.json()["status"] == "ignored"


def test_signature_header_must_use_sha256_prefix(automation_env):
    ok, reason = webhook.verify_signature(b"{}", "sha1=abc", "secret")
    assert not ok and reason == "malformed_signature_header"
    ok, reason = webhook.verify_signature(b"{}", webhook.sign(b"{}", "other"), "secret")
    assert not ok and reason == "signature_mismatch"
