"""Definition-of-Done acceptance test.

Walks the 15 MVP steps from the brief end to end against controlled fixtures:
a signed webhook is the only way in, GitHub is a mock, and every GitHub write is
asserted. No real repository is ever touched.

1 issue opened -> 2 webhook delivered -> 3 signature verified -> 4 processed once
-> 5 calibrated ML model analyses -> 6 priority/completeness/duplicates generated
-> 7 results and model version persisted -> 8 proposal created -> 9 maintainer
reviews -> 10 approves one action -> 11 issue unchanged -> 12 only that action
executed -> 13 GitHub confirms -> 14 visible in Activity -> 15 fully auditable.
"""

from __future__ import annotations

from typing import Any

from src.automation import api as automation_api
from src.automation import webhook
from src.persistence import database
from src.persistence.models import ActionExecution, ActionProposal, AuditEvent, TriageRun

from .automation_conftest import issue_payload, post_webhook
from .test_auth import login

LABELS = [{"name": "bug"}, {"name": "Enhancement"}, {"name": "documentation"}, {"name": "question"}, {"name": "priority: high"}, {"name": "priority: critical"}, {"name": "priority: medium"}, {"name": "priority: low"}]


class RecordingGitHub:
    def __init__(self):
        self.calls: list[tuple[str, Any]] = []
        self.issue = {
            "number": 1234,
            "title": issue_payload(number=1234, title="Sales Invoice submit fails with ValidationError after upgrading to v15")["issue"]["title"],
            "body": issue_payload()["issue"]["body"],
            "state": "open",
            "updated_at": "2026-12-18T10:00:00Z",
            "labels": [],
        }
        self.comments: dict[int, str] = {}

    def get_issue(self, repo: str, number: int) -> dict[str, Any]:
        self.calls.append(("get_issue", f"{repo}#{number}"))
        return self.issue

    def list_labels(self, repo: str) -> list[dict[str, Any]]:
        self.calls.append(("list_labels", repo))
        return LABELS

    def add_label(self, repo: str, number: int, label: str) -> dict[str, Any]:
        self.calls.append(("add_label", label))
        self.issue["labels"].append({"name": label})
        return {"status": 200, "body": [{"name": label, "id": 3}], "object_url": f"https://github.com/{repo}/issues/{number}"}

    def post_comment(self, repo: str, number: int, body_text: str) -> dict[str, Any]:
        self.calls.append(("post_comment", len(body_text)))
        self.comments[number] = body_text
        return {"status": 201, "body": {"id": 77, "html_url": f"https://github.com/{repo}/issues/{number}#issuecomment-77"}, "object_url": f"https://github.com/{repo}/issues/{number}#issuecomment-77"}


def test_mvp_acceptance_walkthrough(automation_client, automation_env, monkeypatch):
    github = RecordingGitHub()
    monkeypatch.setenv("GITHUB_APP_ID", "1234")
    monkeypatch.setenv("GITHUB_PRIVATE_KEY", "test-key-placeholder")
    monkeypatch.setattr(automation_api, "_label_client_factory", lambda session: (lambda installation_id: github))

    def _factory(session):
        def build(installation_id, *_a, **_k):
            return github

        return build

    monkeypatch.setattr(automation_api, "_app_client_factory", _factory)

    # 1-2. A new issue is opened and GitHub posts the webhook.
    payload = issue_payload(number=1234)
    import json

    raw = json.dumps(payload).encode()
    headers = {
        "X-GitHub-Event": "issues",
        "X-GitHub-Delivery": "e2e-delivery-1",
        "Content-Type": "application/json",
        "X-Hub-Signature-256": webhook.sign(raw, "test-webhook-secret"),
    }
    # 3-4. Signature verified; the same delivery replayed is processed once.
    response = automation_client.post("/webhooks/github", content=raw, headers=headers)
    assert response.status_code == 200 and response.json()["status"] == "processed"
    replay = automation_client.post("/webhooks/github", content=raw, headers=headers)
    assert replay.json()["status"] == "duplicate"
    assert replay.json().get("proposal_id") is None
    model_version = response.json()["model_version"]
    proposal_id = response.json()["proposal_id"]
    assert model_version == "triage-v1"

    # 5-7. The calibrated model analysed it; intelligence and version persisted.
    with database.session_scope() as session:
        run = session.query(TriageRun).filter(TriageRun.id == response.json()["triage_run_id"]).one()
        assert session.query(TriageRun).count() == 1
        assert run.candidate_category == "Bug" and run.review_status == "auto_triaged"
        assert run.model_version == "triage-v1" and 0.6 <= run.confidence <= 1.0
        analysis = run.analysis
        assert analysis["classification"]["explanation"]["top_terms"]  # explainable terms
        assert analysis["priority"]["method"] == "weighted_rules_v1" and analysis["priority"]["is_ml_model"] is False
        assert "clarification_questions" in analysis["missing_information"]
        assert "candidates" in analysis["duplicates"]
        assert analysis["llm"]["used"] is False  # no LLM key configured
        assert run.analysis["intelligence"]["category_source"] == "calibrated_linear_svc_artifact"

    # 8. A PENDING proposal exists; nothing was written to GitHub yet.
    assert [c for c in github.calls if c[0] in ("add_label", "post_comment")] == []

    # 9-10. An authenticated maintainer reviews and approves exactly one action.
    me = login(automation_client)
    detail = automation_client.get(f"/approvals/{proposal_id}").json()
    assert detail["state"] == "PENDING" and detail["prediction"]["model_version"] == "triage-v1"
    label_action = next(a for a in detail["actions"] if a["kind"] == "add_label")
    comment_action = next(a for a in detail["actions"] if a["kind"] == "post_comment")
    assert label_action["payload"]["label"] == "bug"

    approved = automation_client.post(
        f"/approvals/{proposal_id}/approve",
        json={"action_ids": [label_action["id"]], "note": "category label is correct"},
        headers={"Origin": "http://localhost:5173", "X-CSRF-Token": me["csrf_token"]},
    )
    assert approved.status_code == 200 and approved.json()["state"] == "APPROVED"
    assert approved.json()["decided_by"] == "maintainer"

    # 11-12. Issue unchanged, so only the approved action is executed.
    executed = automation_client.post(
        f"/approvals/{proposal_id}/execute",
        headers={"Origin": "http://localhost:5173", "X-CSRF-Token": me["csrf_token"]},
    )
    assert executed.status_code == 200
    body = executed.json()
    assert body["state"] == "EXECUTED"
    writes = [c for c in github.calls if c[0] in ("add_label", "post_comment")]
    assert writes == [("add_label", "bug")]  # the comment was NOT posted
    assert github.comments == {}

    # 13. GitHub confirmed the operation and the response was recorded.
    execution_action = next(a for a in body["actions"] if a["id"] == label_action["id"])
    assert execution_action["execution"]["status"] == "executed"
    assert execution_action["execution"]["response_status"] == 200
    assert execution_action["execution"]["github_object_url"].endswith("/issues/1234")
    assert next(a for a in body["actions"] if a["id"] == comment_action["id"])["execution"] is None

    # Re-running is refused: an executed proposal is terminal.
    again = automation_client.post(
        f"/approvals/{proposal_id}/execute",
        headers={"Origin": "http://localhost:5173", "X-CSRF-Token": me["csrf_token"]},
    )
    assert again.status_code == 409

    # 14. The result appears in the Activity feed.
    feed = automation_client.get("/activity", params={"limit": 100}).json()
    event_types = [e["event_type"] for e in feed["items"]]
    for expected in ("webhook.duplicate_ignored", "issue.received", "triage.completed", "proposal.created", "approval.approved", "approval.executing", "github.executed", "approval.executed"):
        assert expected in event_types, expected

    # 15. Everything is auditable: who approved, what ran, and the GitHub response.
    executed_event = next(e for e in feed["items"] if e["event_type"] == "github.executed")
    assert executed_event["actor"] == "maintainer" and executed_event["actor_type"] == "maintainer"
    assert executed_event["detail"]["payload"]["label"] == "bug"
    assert executed_event["detail"]["response_status"] == 200
    assert executed_event["repository"] == "frappe/erpnext" and executed_event["issue_number"] == 1234
    with database.session_scope() as session:
        assert session.query(ActionProposal).one().state == "EXECUTED"
        assert session.query(ActionExecution).count() == 1
        audit_types = {e.event_type for e in session.query(AuditEvent).all()}
        assert {"webhook.duplicate_ignored", "github.executed", "approval.approved"} <= audit_types

    # The dashboard reflects it, and the pre-existing ML evidence endpoints still work.
    summary = automation_client.get("/dashboard/summary").json()
    assert summary["totals"]["issues_analysed"] == 1 and summary["totals"]["successful_actions"] == 1
    assert summary["totals"]["pending_approvals"] == 0
    assert automation_client.get("/model").status_code == 200
    metrics = automation_client.get("/model/metrics").json()
    assert metrics["selected_model"] == "calibrated_linear_svc"
    triage = automation_client.post("/triage", json={"title": "Crash on submit", "repo": "frappe/erpnext"}).json()
    assert triage["classification"]["candidate_category"] in {"Bug", "Feature Request", "Documentation", "Question/Support"}
