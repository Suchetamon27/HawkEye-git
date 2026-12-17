import json

import pytest

GITHUB_EVENTS = {
    "envelope": {"X-GitHub-Event": "issues", "X-GitHub-Delivery": "delivery-1", "Content-Type": "application/json"},
}


def issue_payload(
    *,
    number: int = 42,
    title: str = "Sales Invoice submit fails with ValidationError after upgrading to v15",
    body: str | None = None,
    action: str = "opened",
    repo: str = "frappe/erpnext",
    installation_id: int = 12345,
    private: bool = False,
    labels: list[str] | None = None,
    updated_at: str = "2026-12-18T10:00:00Z",
    pull_request: bool = False,
) -> dict:
    body = body if body is not None else (
        "### Steps to reproduce\n1. Create a Sales Invoice\n2. Click Submit\n\n"
        "### Expected behaviour\nThe invoice is saved.\n\n"
        "### Actual behaviour\nSubmission fails with a zero grand total.\n\n"
        "```\nTraceback (most recent call last):\nValidationError: Grand Total cannot be zero\n```\n\nVersion v15.38.0"
    )
    issue = {
        "id": 9000 + number,
        "number": number,
        "title": title,
        "body": body,
        "state": "open",
        "html_url": f"https://github.com/{repo}/issues/{number}",
        "user": {"login": "reporter"},
        "labels": [{"name": name} for name in (labels or [])],
        "updated_at": updated_at,
        "created_at": "2026-12-18T09:00:00Z",
    }
    if pull_request:
        issue["pull_request"] = {"url": "https://api.github.com/repos/x/y/pulls/1"}
    return {
        "action": action,
        "issue": issue,
        "repository": {"id": 555, "full_name": repo, "private": private, "name": repo.split("/")[1], "owner": {"login": repo.split("/")[0]}},
        "installation": {"id": installation_id},
        "sender": {"login": "reporter"},
    }


@pytest.fixture
def make_payload():
    return issue_payload


def signed(secret: str, body: bytes) -> dict:
    from src.automation import webhook

    return {**GITHUB_EVENTS["envelope"], "X-Hub-Signature-256": webhook.sign(body, secret)}


def post_webhook(client, payload: dict, *, secret: str = "test-webhook-secret", delivery: str = "delivery-1", event: str = "issues", signature: str | None = None):
    from src.automation import webhook

    body = json.dumps(payload).encode()
    headers = {
        "X-GitHub-Event": event,
        "X-GitHub-Delivery": delivery,
        "Content-Type": "application/json",
        "X-Hub-Signature-256": signature if signature is not None else webhook.sign(body, secret),
    }
    return client.post("/webhooks/github", content=body, headers=headers)
