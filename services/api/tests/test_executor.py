"""Executor safety tests. Every GitHub call is mocked; no real write is ever made."""

from __future__ import annotations

from typing import Any

import pytest

from src.automation import executor, github_app, proposals
from src.automation.github_app import GitHubAppError
from src.persistence import database
from src.persistence.models import ActionExecution, ActionProposal
from src.persistence.time_utils import utcnow

from .automation_conftest import issue_payload, post_webhook
from tests.test_auth import login

REMOTE_LABELS = [{"name": "bug"}, {"name": "Enhancement"}, {"name": "question"}, {"name": "documentation"}, {"name": "priority: high"}, {"name": "priority: critical"}, {"name": "priority: medium"}, {"name": "priority: low"}]


class FakeApp:
    """Stands in for GitHubAppClient. Records every call."""

    def __init__(self, *, remote: dict[str, Any] | None = None, labels: list[dict[str, Any]] | None = None, fail_on: set[str] | None = None):
        self.calls: list[tuple[str, tuple, dict]] = []
        self.remote = remote if remote is not None else self._default_remote()
        self.labels = labels if labels is not None else list(REMOTE_LABELS)
        self.fail_on = fail_on or set()

    @staticmethod
    def _default_remote() -> dict[str, Any]:
        return {
            "number": 42,
            "title": "Sales Invoice submit fails with ValidationError after upgrading to v15",
            "body": issue_payload()["issue"]["body"],
            "state": "open",
            "updated_at": "2026-12-18T10:00:00Z",
            "labels": [],
        }

    def get_issue(self, repo: str, number: int) -> dict[str, Any]:
        self.calls.append(("get_issue", (repo, number), {}))
        if "get_issue" in self.fail_on:
            raise GitHubAppError(502, "GitHub is unreachable")
        return self.remote

    def list_labels(self, repo: str) -> list[dict[str, Any]]:
        self.calls.append(("list_labels", (repo,), {}))
        if "list_labels" in self.fail_on:
            raise GitHubAppError(403, "Resource not accessible by integration")
        return self.labels

    def add_label(self, repo: str, number: int, label: str) -> dict[str, Any]:
        self.calls.append(("add_label", (repo, number, label), {}))
        if "add_label" in self.fail_on:
            raise GitHubAppError(422, "Validation Failed")
        self.remote["labels"] = [*self.remote.get("labels", []), {"name": label}]
        return {"status": 200, "body": [{"name": label, "id": 1}], "object_url": f"https://github.com/{repo}/issues/{number}"}

    def post_comment(self, repo: str, number: int, body_text: str) -> dict[str, Any]:
        self.calls.append(("post_comment", (repo, number, body_text[:40]), {"chars": len(body_text)}))
        if "post_comment" in self.fail_on:
            raise GitHubAppError(410, "Gone")
        return {"status": 201, "body": {"id": 555, "html_url": f"https://github.com/{repo}/issues/{number}#issuecomment-555"}, "object_url": f"https://github.com/{repo}/issues/{number}#issuecomment-555"}

    # ---- helpers used by the tests -------------------------------------------
    @property
    def writes(self) -> list[tuple]:
        return [c for c in self.calls if c[0] in ("add_label", "post_comment")]


@pytest.fixture
def pipeline(automation_client, automation_env, monkeypatch):
    """A processed issue with a PENDING proposal whose actions were validated against FakeApp labels.

    Returns (client, FakeApp, proposal_id, action ids).
    """
    fake = FakeApp()
    monkeypatch.setenv("GITHUB_APP_ID", "1234")
    monkeypatch.setenv("GITHUB_PRIVATE_KEY", "-----BEGIN PRIVATE KEY-----\nnot-a-real-key\n-----END PRIVATE KEY-----")
    from src.automation import api as automation_api

    monkeypatch.setattr(automation_api, "_label_client_factory", lambda session: (lambda installation_id: fake))
    def _factory(session):
        def build(installation_id, *_args, **_kwargs):
            return fake

        return build

    monkeypatch.setattr(automation_api, "_app_client_factory", _factory)
    post_webhook(automation_client, issue_payload(), delivery="d-exec")
    with database.session_scope() as session:
        proposal = session.query(ActionProposal).first()
        proposal_id = proposal.id
        action_ids = {a.kind + ":" + str(a.payload.get("purpose") or a.payload.get("label")): a.id for a in proposal.actions}
    return automation_client, fake, proposal_id, action_ids


def approve_all(client, proposal_id: int, action_ids: list[int]) -> dict:
    me = login(client)
    r = client.post(
        f"/approvals/{proposal_id}/approve",
        json={"action_ids": action_ids},
        headers={"Origin": "http://localhost:5173", "X-CSRF-Token": me["csrf_token"]},
    )
    assert r.status_code == 200, r.text
    return me


def test_execute_applies_only_approved_actions_and_records_the_response(pipeline):
    client, fake, proposal_id, action_ids = pipeline
    label_id = action_ids["add_label:category"]
    comment_id = action_ids["post_comment:triage_summary"]
    me = approve_all(client, proposal_id, [label_id])

    r = client.post(f"/approvals/{proposal_id}/execute", headers={"Origin": "http://localhost:5173", "X-CSRF-Token": me["csrf_token"]})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["state"] == "EXECUTED"
    assert [c[0] for c in fake.writes] == ["add_label"]  # the unapproved comment was not posted
    order = [c[0] for c in fake.calls]
    assert order == ["list_labels", "get_issue", "add_label"]  # the issue is re-read before the only write
    execution = next(a["execution"] for a in body["actions"] if a["id"] == label_id)
    assert execution["status"] == "executed" and execution["response_status"] == 200
    assert execution["executed_by"] == "maintainer"
    assert body["execution"]["executed"][0]["payload"]["label"] == "bug"
    assert body["execution"]["error"] is None
    assert any(e["event_type"] == "github.executed" for e in body["history"])


def test_executed_proposal_cannot_be_executed_again(pipeline):
    client, fake, proposal_id, action_ids = pipeline
    me = approve_all(client, proposal_id, [action_ids["add_label:category"]])
    headers = {"Origin": "http://localhost:5173", "X-CSRF-Token": me["csrf_token"]}
    first = client.post(f"/approvals/{proposal_id}/execute", headers=headers)
    assert first.status_code == 200 and first.json()["state"] == "EXECUTED"
    second = client.post(f"/approvals/{proposal_id}/execute", headers=headers)
    assert second.status_code == 409 and second.headers["x-error-code"] == "already_executed"
    assert len(fake.writes) == 1


def test_stale_issue_invalidates_the_approval_without_any_write(pipeline):
    client, fake, proposal_id, action_ids = pipeline
    me = approve_all(client, proposal_id, [action_ids["add_label:category"]])
    fake.remote["title"] = "A maintainer renamed the issue after the proposal was reviewed"
    r = client.post(f"/approvals/{proposal_id}/execute", headers={"Origin": "http://localhost:5173", "X-CSRF-Token": me["csrf_token"]})
    assert r.status_code == 200
    body = r.json()
    assert body["state"] == "EXPIRED"
    assert "changed since it was reviewed" in body["execution"]["error"]
    assert body["execution"]["skipped"][0]["reason"] == "stale_snapshot"
    assert fake.writes == []  # nothing was written to GitHub
    assert any(e["event_type"] == "approval.expired" for e in body["history"])


def test_updated_at_change_alone_is_treated_as_stale(pipeline):
    client, fake, proposal_id, action_ids = pipeline
    me = approve_all(client, proposal_id, [action_ids["add_label:category"]])
    fake.remote["updated_at"] = "2026-12-18T11:30:00Z"
    r = client.post(f"/approvals/{proposal_id}/execute", headers={"Origin": "http://localhost:5173", "X-CSRF-Token": me["csrf_token"]})
    assert r.json()["state"] == "EXPIRED" and fake.writes == []


def test_label_already_present_is_skipped_not_reapplied(pipeline):
    client, fake, proposal_id, action_ids = pipeline
    fake.remote["labels"] = [{"name": "bug"}]
    me = approve_all(client, proposal_id, [action_ids["add_label:category"]])
    body = client.post(f"/approvals/{proposal_id}/execute", headers={"Origin": "http://localhost:5173", "X-CSRF-Token": me["csrf_token"]}).json()
    assert body["state"] == "EXECUTED"
    assert fake.writes == []
    assert body["execution"]["skipped"][0]["reason"] == "label_already_present"


def test_github_failure_marks_the_proposal_failed_and_retry_is_idempotent(pipeline, monkeypatch):
    client, fake, proposal_id, action_ids = pipeline
    me = approve_all(client, proposal_id, [action_ids["add_label:category"]])
    headers = {"Origin": "http://localhost:5173", "X-CSRF-Token": me["csrf_token"]}
    fake.fail_on = {"add_label"}
    failed = client.post(f"/approvals/{proposal_id}/execute", headers=headers).json()
    assert failed["state"] == "FAILED"
    assert failed["execution"]["failed"][0]["error"] == "Validation Failed"
    assert any(e["event_type"] == "github.execution_failed" for e in failed["history"])

    # Retry after GitHub recovers: the same action executes once.
    fake.fail_on = set()
    retried = client.post(f"/approvals/{proposal_id}/execute", headers=headers).json()
    assert retried["state"] == "EXECUTED"
    assert len([c for c in fake.writes if c[0] == "add_label"]) == 2  # one failed attempt + one success
    with database.session_scope() as session:
        rows = session.query(ActionExecution).all()
        assert len(rows) == 1 and rows[0].attempt == 2 and rows[0].status == "executed"


def test_partial_execution_is_reported_and_only_the_missing_action_is_retried(pipeline):
    client, fake, proposal_id, action_ids = pipeline
    me = approve_all(client, proposal_id, [action_ids["add_label:category"], action_ids["post_comment:triage_summary"]])
    headers = {"Origin": "http://localhost:5173", "X-CSRF-Token": me["csrf_token"]}
    fake.fail_on = {"post_comment"}
    partial = client.post(f"/approvals/{proposal_id}/execute", headers=headers).json()
    assert partial["state"] == "PARTIALLY_EXECUTED"
    assert len(partial["execution"]["executed"]) == 1 and len(partial["execution"]["failed"]) == 1

    fake.fail_on = set()
    retried = client.post(f"/approvals/{proposal_id}/execute", headers=headers).json()
    assert retried["state"] == "EXECUTED"
    # The label that already succeeded was skipped, not applied twice.
    assert [c[0] for c in fake.writes] == ["add_label", "post_comment", "post_comment"]
    assert retried["execution"]["skipped"][0]["reason"] == "already_executed"


def test_preflight_read_failure_leaves_the_proposal_approved(pipeline):
    client, fake, proposal_id, action_ids = pipeline
    me = approve_all(client, proposal_id, [action_ids["add_label:category"]])
    fake.fail_on = {"get_issue"}
    body = client.post(f"/approvals/{proposal_id}/execute", headers={"Origin": "http://localhost:5173", "X-CSRF-Token": me["csrf_token"]}).json()
    assert body["state"] == "APPROVED"
    assert "re-read failed" in body["execution"]["error"]
    assert fake.writes == []
    assert any(e["event_type"] == "execution.preflight_failed" for e in body["history"])


def test_prohibited_action_kinds_are_refused_before_any_http_call(automation_client, automation_env, pipeline):
    """Even if a stored action row were tampered with, the executor refuses it."""
    client, fake, proposal_id, _ = pipeline
    me = login(client)
    with database.session_scope() as session:
        proposal = session.query(ActionProposal).filter(ActionProposal.id == proposal_id).first()
        action = proposal.actions[0]
        action.kind = "close_issue"
        action.payload = {"reason": "duplicate"}
        tampered_action_id = action.id
        session.commit()
    approve_all(client, proposal_id, [tampered_action_id])
    r = client.post(f"/approvals/{proposal_id}/execute", headers={"Origin": "http://localhost:5173", "X-CSRF-Token": me["csrf_token"]})
    assert r.status_code == 403 and r.headers["x-error-code"] == "csrf_failed"  # CSRF still applies to this route
    with database.session_scope() as session:
        proposal = session.query(ActionProposal).filter(ActionProposal.id == proposal_id).first()
        with pytest.raises(executor.ExecutionBlocked) as blocked:
            executor.execute_proposal(session, proposal, maintainer="maintainer", client=fake)
        assert blocked.value.code == "action_not_allowed"
    assert fake.writes == []
    assert not any(call[0] == "get_issue" for call in fake.calls)  # refused before any HTTP


def test_executor_refuses_a_maintainer_without_repository_permission(pipeline):
    client, fake, proposal_id, action_ids = pipeline
    approve_all(client, proposal_id, [action_ids["add_label:category"]])
    with database.session_scope() as session:
        proposal = session.query(ActionProposal).filter(ActionProposal.id == proposal_id).first()
        with pytest.raises(executor.ExecutionBlocked) as blocked:
            executor.execute_proposal(session, proposal, maintainer="stranger", client=fake)
        assert blocked.value.code == "repository_not_allowlisted"
        assert fake.writes == []


def test_dry_run_mode_performs_no_github_write(pipeline, monkeypatch):
    client, fake, proposal_id, action_ids = pipeline
    me = approve_all(client, proposal_id, [action_ids["add_label:category"]])
    monkeypatch.setenv("EXECUTOR_DRY_RUN", "1")
    body = client.post(f"/approvals/{proposal_id}/execute", headers={"Origin": "http://localhost:5173", "X-CSRF-Token": me["csrf_token"]}).json()
    assert fake.writes == []
    assert body["execution"]["skipped"][0]["reason"] == "dry_run_executor_enabled"
    assert body["state"] == "EXECUTED"  # the proposal is consumed, nothing was written


def test_no_installation_blocks_execution_before_any_http_call(automation_client, automation_env, db, monkeypatch):
    monkeypatch.setenv("GITHUB_APP_ID", "1")
    monkeypatch.setenv("GITHUB_PRIVATE_KEY", "key")
    monkeypatch.setenv("ALLOWED_MAINTAINERS", "maintainer")
    post_webhook(automation_client, issue_payload(installation_id=0), delivery="d-noinst")
    from tests.test_auth import login as _login

    me = _login(automation_client)
    with database.session_scope() as session:
        proposal = session.query(ActionProposal).first()
        proposal.issue.repository.installation_id = None
        session.commit()
        pid = proposal.id
        action_id = proposal.actions[0].id
    me = approve_all(automation_client, pid, [action_id])
    r = automation_client.post(f"/approvals/{pid}/execute", headers={"Origin": "http://localhost:5173", "X-CSRF-Token": me["csrf_token"]})
    assert r.status_code == 409 and r.headers["x-error-code"] == "installation_missing"


def test_unapproved_proposal_cannot_be_executed(pipeline):
    client, fake, proposal_id, _ = pipeline
    me = login(client)
    r = client.post(f"/approvals/{proposal_id}/execute", headers={"Origin": "http://localhost:5173", "X-CSRF-Token": me["csrf_token"]})
    assert r.status_code == 409 and r.headers["x-error-code"] == "not_approved"
    assert fake.writes == []


def test_github_app_jwt_is_rs256_and_short_lived(automation_env, monkeypatch):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
    monkeypatch.setenv("GITHUB_APP_ID", "1234")
    monkeypatch.setenv("GITHUB_PRIVATE_KEY", pem)
    token = github_app.app_jwt()
    import jwt as pyjwt

    claims = pyjwt.decode(token, key.public_key(), algorithms=["RS256"], options={"verify_exp": False})
    assert claims["iss"] == "1234" and claims["exp"] - claims["iat"] <= 600
    header = pyjwt.get_unverified_header(token)
    assert header["alg"] == "RS256"


def test_installation_token_is_cached_and_scoped(automation_env, monkeypatch):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
    monkeypatch.setenv("GITHUB_APP_ID", "1234")
    monkeypatch.setenv("GITHUB_PRIVATE_KEY", pem)
    github_app.clear_token_cache()
    calls = []

    def fake_request(method, url, *, headers=None, json_body=None, timeout=15, allowed_methods=None):
        calls.append((method, url))
        return 201, {"token": "ghs_test", "expires_at": "2030-01-01T00:00:00Z"}, {}

    monkeypatch.setattr(github_app, "request_json", fake_request)
    assert github_app.installation_token(99) == "ghs_test"
    assert github_app.installation_token(99) == "ghs_test"
    assert len(calls) == 1 and calls[0][1].endswith("/app/installations/99/access_tokens")
    assert github_app.installation_token(100) == "ghs_test" and len(calls) == 2

    monkeypatch.setenv("ALLOWED_INSTALLATIONS", "100")
    with pytest.raises(github_app.GitHubAppError) as exc:
        github_app.installation_token(99, force_refresh=True)
    assert exc.value.status == 403
    github_app.clear_token_cache()


def test_github_app_client_only_exposes_allowlisted_mutations(automation_env):
    public = {name for name in dir(github_app.GitHubAppClient) if not name.startswith("_")}
    assert public == {"get_issue", "list_labels", "add_label", "post_comment"}
    for forbidden in ("close", "assign", "merge", "lock", "delete", "label_issue", "update_issue"):
        assert not any(forbidden in name for name in public)


def test_read_only_github_client_still_only_does_get():
    import ast
    from pathlib import Path

    from src import github_read

    tree = ast.parse(Path(github_read.__file__).read_text())
    methods = {kw.value.value for n in ast.walk(tree) if isinstance(n, ast.Call) for kw in n.keywords if kw.arg == "method" and isinstance(kw.value, ast.Constant)}
    assert methods == {"GET"}


def test_label_validation_uses_real_repository_labels(pipeline):
    client, fake, proposal_id, action_ids = pipeline
    with database.session_scope() as session:
        proposal = session.query(ActionProposal).filter(ActionProposal.id == proposal_id).first()
        label_actions = [a for a in proposal.actions if a.kind == "add_label"]
        assert [a.payload["label"] for a in label_actions] == ["bug"]  # mapped from the model's Bug prediction
        assert all(a.payload["label"] in {x["name"] for x in REMOTE_LABELS} for a in label_actions)


def test_priority_label_is_proposed_only_when_the_repository_defines_it(pipeline):
    client, fake, proposal_id, _ = pipeline
    with database.session_scope() as session:
        proposal = session.query(ActionProposal).filter(ActionProposal.id == proposal_id).first()
        kinds = [(a.kind, a.payload.get("purpose")) for a in proposal.actions]
    assert ("add_label", "priority") not in kinds  # this issue's heuristic priority is 'low'
    high = executor.content_fingerprint("x", "y")
    assert len(high) == 64


def test_proposal_generation_without_a_label_list_proposes_no_labels(automation_client, automation_env, monkeypatch):
    from src.automation import api as automation_api

    monkeypatch.setenv("GITHUB_APP_ID", "1234")
    monkeypatch.setenv("GITHUB_PRIVATE_KEY", "key")
    fake = FakeApp(fail_on={"list_labels"})
    monkeypatch.setattr(automation_api, "_label_client_factory", lambda session: (lambda installation_id: fake))
    post_webhook(automation_client, issue_payload(), delivery="d-nolabels")
    with database.session_scope() as session:
        proposal = session.query(ActionProposal).first()
        assert [a.kind for a in proposal.actions] == ["post_comment"]
        events = session.query(__import__("src.persistence.models", fromlist=["AuditEvent"]).AuditEvent).filter_by(event_type="proposal.created").all()
        assert events and events[0].detail["decision_trace"]["skipped"][0]["reason"] == "repository_labels_unavailable"


# ---- live-path regressions (found by running the API for real, not by the doubles) ----


def test_app_client_factory_matches_the_executor_calling_convention():
    """The real factory must accept (installation_id, session).

    The earlier implementation returned `lambda installation_id: ...` while the executor
    called `factory(installation_id, session)`. Test doubles accepted *args, so the suite
    stayed green and production raised TypeError -> HTTP 500. This pins the contract.
    """
    from src.automation import api as automation_api

    factory = automation_api._app_client_factory(session=None)
    client = factory(4242, None)
    assert isinstance(client, github_app.GitHubAppClient)
    assert client.installation_id == 4242
    # one-argument call still works for older callers
    assert isinstance(factory(4242), github_app.GitHubAppClient)


def test_execute_without_a_configured_github_app_is_refused_cleanly(automation_client, automation_env, monkeypatch):
    """No App credentials -> a 409 explanation, never an unhandled TypeError/500."""
    from src.automation import api as automation_api

    monkeypatch.delenv("GITHUB_APP_ID", raising=False)
    monkeypatch.delenv("GITHUB_PRIVATE_KEY", raising=False)
    monkeypatch.delenv("GITHUB_PRIVATE_KEY_PATH", raising=False)
    post_webhook(automation_client, issue_payload(number=501), delivery="d-noapp")

    with database.session_scope() as session:
        proposal = session.query(ActionProposal).first()
        proposal_id = proposal.id
        action_id = proposal.actions[0].id
    login(automation_client, "maintainer")
    csrf = automation_client.get("/auth/me").json()["csrf_token"]
    r = automation_client.post(f"/approvals/{proposal_id}/approve", json={"action_ids": [action_id]}, headers={"X-CSRF-Token": csrf})
    assert r.status_code == 200, r.text

    r = automation_client.post(f"/approvals/{proposal_id}/execute", headers={"X-CSRF-Token": csrf})
    assert r.status_code == 409, r.text
    assert r.headers.get("x-error-code") == "github_app_not_configured"
    assert "not configured" in r.json()["detail"]
    # nothing was written anywhere: the approval is intact and no execution row exists
    with database.session_scope() as session:
        proposal = session.query(ActionProposal).filter(ActionProposal.id == proposal_id).first()
        assert proposal.state == "APPROVED"
        assert session.query(ActionExecution).count() == 0


def test_build_client_tolerates_one_argument_factories(monkeypatch):
    """A factory that only takes installation_id still works (older test doubles)."""
    calls: list[tuple] = []

    class Dummy:
        def __init__(self, *args):
            calls.append(args)

    one_arg = lambda installation_id: Dummy("one", installation_id)  # noqa: E731
    two_arg = lambda installation_id, session: Dummy("two", installation_id, session)  # noqa: E731

    assert executor._build_client(one_arg, 99, None).__class__ is Dummy
    assert calls[-1] == ("one", 99)
    assert executor._build_client(two_arg, 99, "sess").__class__ is Dummy
    assert calls[-1] == ("two", 99, "sess")
    # a factory with *args passes both, which is what the real GitHubAppClient expects
    star = lambda *a: Dummy(*a)  # noqa: E731
    executor._build_client(star, 99, "sess")
    assert calls[-1] == (99, "sess")


def test_refused_execution_is_audited(automation_client, automation_env, monkeypatch):
    """A blocked execute attempt leaves an audit row: who tried, on what, and why not."""
    monkeypatch.delenv("GITHUB_APP_ID", raising=False)
    monkeypatch.delenv("GITHUB_PRIVATE_KEY", raising=False)
    monkeypatch.delenv("GITHUB_PRIVATE_KEY_PATH", raising=False)
    post_webhook(automation_client, issue_payload(number=502), delivery="d-refused")
    with database.session_scope() as session:
        proposal = session.query(ActionProposal).first()
        proposal_id, action_id = proposal.id, proposal.actions[0].id
    login(automation_client, "maintainer")
    csrf = automation_client.get("/auth/me").json()["csrf_token"]
    automation_client.post(f"/approvals/{proposal_id}/approve", json={"action_ids": [action_id]}, headers={"X-CSRF-Token": csrf})
    r = automation_client.post(f"/approvals/{proposal_id}/execute", headers={"X-CSRF-Token": csrf})
    assert r.status_code == 409
    from src.persistence.models import AuditEvent

    with database.session_scope() as session:
        row = session.query(AuditEvent).filter_by(event_type="approval.execute_refused").first()
        assert row is not None
        assert row.actor == "maintainer" and row.actor_type == "maintainer"
        assert row.proposal_id == proposal_id
        assert row.detail["code"] == "github_app_not_configured"


def test_dry_run_executes_without_any_github_app_or_credentials(automation_client, automation_env, monkeypatch):
    """EXECUTOR_DRY_RUN=1 must reach EXECUTED with no App, no JWT and no network.

    It previously failed at the preflight GitHub re-read (which needs a signed JWT before
    the dry-run branch is ever reached), so the documented demo mode did not work.
    """
    monkeypatch.delenv("GITHUB_APP_ID", raising=False)
    monkeypatch.delenv("GITHUB_PRIVATE_KEY", raising=False)
    monkeypatch.delenv("GITHUB_PRIVATE_KEY_PATH", raising=False)
    monkeypatch.setenv("EXECUTOR_DRY_RUN", "1")
    post_webhook(automation_client, issue_payload(number=503), delivery="d-dry")
    with database.session_scope() as session:
        proposal = session.query(ActionProposal).first()
        proposal_id, action_id = proposal.id, proposal.actions[0].id
    login(automation_client, "maintainer")
    csrf = automation_client.get("/auth/me").json()["csrf_token"]
    automation_client.post(f"/approvals/{proposal_id}/approve", json={"action_ids": [action_id]}, headers={"X-CSRF-Token": csrf})
    r = automation_client.post(f"/approvals/{proposal_id}/execute", headers={"X-CSRF-Token": csrf})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["state"] == "EXECUTED"
    assert body["execution"]["executed"] == []
    assert body["execution"]["skipped"][0]["reason"] == "dry_run_executor_enabled"
    with database.session_scope() as session:
        assert session.query(ActionExecution).filter_by(status="skipped_already_applied").count() == 1
