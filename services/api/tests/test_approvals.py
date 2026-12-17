"""Approval state machine, editing, expiry and rejection guarantees."""

from __future__ import annotations

from datetime import timedelta

import pytest

from src.automation import approvals, proposals
from src.persistence import database
from src.persistence.models import ActionExecution, ActionProposal
from src.persistence.time_utils import utcnow

from .automation_conftest import issue_payload, post_webhook


@pytest.fixture
def proposal_setup(automation_client, automation_env):
    post_webhook(automation_client, issue_payload(), delivery="d-approval")
    with database.session_scope() as session:
        proposal = session.query(ActionProposal).first()
        proposal_id = proposal.id
        actions = [(a.id, a.kind, a.payload) for a in proposal.actions]
    return proposal_id, actions


def test_proposal_is_created_pending_with_allowlisted_actions(automation_client, automation_env, proposal_setup):
    from tests.test_auth import login

    login(automation_client)
    proposal_id, actions = proposal_setup
    kinds = {kind for _id, kind, _payload in actions}
    assert kinds <= {"add_label", "post_comment"}
    assert actions, "the model's Bug prediction should produce at least one proposed action"
    detail = automation_client.get(f"/approvals/{proposal_id}").json()
    assert detail["state"] == "PENDING"
    assert detail["prediction"]["model_version"] == "triage-v1"
    assert all(a["approved"] is False for a in detail["actions"])


def test_approve_selects_only_the_requested_actions(automation_client, automation_env, proposal_setup):
    from tests.test_auth import login

    me = login(automation_client)
    proposal_id, actions = proposal_setup
    target = actions[0][0]
    r = automation_client.post(
        f"/approvals/{proposal_id}/approve",
        json={"action_ids": [target], "note": "looks right"},
        headers={"Origin": "http://localhost:5173", "X-CSRF-Token": me["csrf_token"]},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["state"] == "APPROVED" and body["decided_by"] == "maintainer" and body["decision_note"] == "looks right"
    assert [a["approved"] for a in body["actions"]] == [a["id"] == target for a in body["actions"]]


def test_approve_rejects_action_ids_from_another_proposal(automation_client, automation_env):
    from tests.test_auth import login

    post_webhook(automation_client, issue_payload(number=7), delivery="d-other-1")
    post_webhook(automation_client, issue_payload(number=8), delivery="d-other-2")
    me = login(automation_client)
    headers = {"Origin": "http://localhost:5173", "X-CSRF-Token": me["csrf_token"]}
    items = automation_client.get("/approvals").json()["items"]
    first, second = items[0], items[1]
    foreign_action_id = second["actions"][0]["id"]
    r = automation_client.post(
        f"/approvals/{first['id']}/approve",
        json={"action_ids": [foreign_action_id]},
        headers=headers,
    )
    assert r.status_code == 422 and "do not belong to proposal" in r.json()["detail"]
    with database.session_scope() as session:
        assert session.query(ActionProposal).filter(ActionProposal.id == first["id"]).first().state == "PENDING"


def test_approve_with_unknown_action_id_is_422(automation_client, automation_env, proposal_setup):
    from tests.test_auth import login

    me = login(automation_client)
    proposal_id, _ = proposal_setup
    r = automation_client.post(
        f"/approvals/{proposal_id}/approve",
        json={"action_ids": [123456]},
        headers={"Origin": "http://localhost:5173", "X-CSRF-Token": me["csrf_token"]},
    )
    assert r.status_code == 422 and "do not belong to proposal" in r.json()["detail"]


def test_approve_without_any_action_is_422(automation_client, automation_env, proposal_setup):
    from tests.test_auth import login

    me = login(automation_client)
    proposal_id, _ = proposal_setup
    r = automation_client.post(
        f"/approvals/{proposal_id}/approve",
        json={"action_ids": []},
        headers={"Origin": "http://localhost:5173", "X-CSRF-Token": me["csrf_token"]},
    )
    assert r.status_code == 422


def test_rejected_proposal_can_never_be_approved_or_executed(automation_client, automation_env, proposal_setup):
    from src.automation import executor
    from tests.test_auth import login

    me = login(automation_client)
    headers = {"Origin": "http://localhost:5173", "X-CSRF-Token": me["csrf_token"]}
    proposal_id, actions = proposal_setup
    rejected = automation_client.post(f"/approvals/{proposal_id}/reject", json={"note": "not a bug"}, headers=headers)
    assert rejected.status_code == 200 and rejected.json()["state"] == "REJECTED"

    approve_again = automation_client.post(f"/approvals/{proposal_id}/approve", json={"action_ids": [actions[0][0]]}, headers=headers)
    assert approve_again.status_code == 409 and approve_again.headers["x-error-code"] == "invalid_transition"

    execute = automation_client.post(f"/approvals/{proposal_id}/execute", headers=headers)
    assert execute.status_code == 409 and execute.headers["x-error-code"] == "rejected"

    with database.session_scope() as session:
        proposal = session.query(ActionProposal).first()
        with pytest.raises(executor.ExecutionBlocked) as blocked:
            executor.execute_proposal(session, proposal, maintainer="maintainer")
        assert blocked.value.code == "rejected"
        assert session.query(ActionExecution).count() == 0


def test_revoke_blocks_execution(automation_client, automation_env, proposal_setup):
    from tests.test_auth import login

    me = login(automation_client)
    headers = {"Origin": "http://localhost:5173", "X-CSRF-Token": me["csrf_token"]}
    proposal_id, actions = proposal_setup
    automation_client.post(f"/approvals/{proposal_id}/approve", json={"action_ids": [actions[0][0]]}, headers=headers)
    revoked = automation_client.post(f"/approvals/{proposal_id}/revoke", json={"note": "changed my mind"}, headers=headers)
    assert revoked.status_code == 200 and revoked.json()["state"] == "REVOKED"
    assert all(a["approved"] is False for a in revoked.json()["actions"])
    execute = automation_client.post(f"/approvals/{proposal_id}/execute", headers=headers)
    assert execute.status_code == 409 and execute.headers["x-error-code"] == "revoked"


def test_expired_proposal_is_marked_expired_and_cannot_be_approved(automation_client, automation_env, proposal_setup):
    from tests.test_auth import login

    me = login(automation_client)
    headers = {"Origin": "http://localhost:5173", "X-CSRF-Token": me["csrf_token"]}
    proposal_id, actions = proposal_setup
    with database.session_scope() as session:
        proposal = session.query(ActionProposal).filter(ActionProposal.id == proposal_id).first()
        proposal.expires_at = utcnow() - timedelta(minutes=1)
    # Any read sweeps the TTL and records the transition.
    detail = automation_client.get(f"/approvals/{proposal_id}").json()
    assert detail["state"] == "EXPIRED"
    r = automation_client.post(f"/approvals/{proposal_id}/approve", json={"action_ids": [actions[0][0]]}, headers=headers)
    assert r.status_code == 409 and r.headers["x-error-code"] == "invalid_transition"
    assert any(e["event_type"] == "approval.expired" for e in detail["history"])


def test_expired_approval_cannot_be_executed(automation_client, automation_env, proposal_setup):
    from tests.test_auth import login

    me = login(automation_client)
    headers = {"Origin": "http://localhost:5173", "X-CSRF-Token": me["csrf_token"]}
    proposal_id, actions = proposal_setup
    automation_client.post(f"/approvals/{proposal_id}/approve", json={"action_ids": [actions[0][0]]}, headers=headers)
    with database.session_scope() as session:
        proposal = session.query(ActionProposal).filter(ActionProposal.id == proposal_id).first()
        proposal.expires_at = utcnow() - timedelta(seconds=1)
    r = automation_client.post(f"/approvals/{proposal_id}/execute", headers=headers)
    assert r.status_code == 409 and r.headers["x-error-code"] == "expired"


def test_state_machine_rejects_invalid_transitions(automation_env):
    assert approvals.can_transition("PENDING", "APPROVED")
    assert not approvals.can_transition("PENDING", "EXECUTING")
    assert not approvals.can_transition("REJECTED", "APPROVED")
    assert not approvals.can_transition("EXECUTED", "EXECUTED")
    assert not approvals.can_transition("EXPIRED", "EXECUTING")
    for terminal in ("REJECTED", "EXECUTED", "EXPIRED", "REVOKED"):
        assert approvals.ALLOWED[terminal] == frozenset()


def test_maintainer_can_edit_and_remove_actions_before_approval(automation_client, automation_env, proposal_setup):
    from tests.test_auth import login

    me = login(automation_client)
    headers = {"Origin": "http://localhost:5173", "X-CSRF-Token": me["csrf_token"]}
    proposal_id, actions = proposal_setup
    comment_action = next(a for a in actions if a[1] == "post_comment")
    edited = automation_client.patch(
        f"/approvals/{proposal_id}/actions/{comment_action[0]}",
        json={"payload": {"body": "Edited by the maintainer before approval."}, "rationale": "shortened"},
        headers=headers,
    )
    assert edited.status_code == 200
    changed = next(a for a in edited.json()["actions"] if a["id"] == comment_action[0])
    assert changed["payload"]["body"] == "Edited by the maintainer before approval."
    assert changed["rationale"] == "shortened"

    # Removing the only remaining action is refused: a proposal must keep one.
    alone = automation_client.delete(f"/approvals/{proposal_id}/actions/{comment_action[0]}", headers=headers)
    assert alone.status_code == 422

    invalid = automation_client.patch(
        f"/approvals/{proposal_id}/actions/{comment_action[0]}", json={"payload": {"body": ""}}, headers=headers
    )
    assert invalid.status_code == 422


def test_actions_cannot_be_edited_after_approval(automation_client, automation_env, proposal_setup):
    from tests.test_auth import login

    me = login(automation_client)
    headers = {"Origin": "http://localhost:5173", "X-CSRF-Token": me["csrf_token"]}
    proposal_id, actions = proposal_setup
    automation_client.post(f"/approvals/{proposal_id}/approve", json={"action_ids": [actions[0][0]]}, headers=headers)
    r = automation_client.patch(
        f"/approvals/{proposal_id}/actions/{actions[0][0]}", json={"payload": {"label": "other"}}, headers=headers
    )
    assert r.status_code == 422


def test_approval_records_the_maintainer_identity_in_the_audit_trail(automation_client, automation_env, proposal_setup):
    from tests.test_auth import login

    me = login(automation_client)
    proposal_id, actions = proposal_setup
    automation_client.post(
        f"/approvals/{proposal_id}/approve",
        json={"action_ids": [actions[0][0]]},
        headers={"Origin": "http://localhost:5173", "X-CSRF-Token": me["csrf_token"]},
    )
    activity = automation_client.get("/activity", params={"limit": 50}).json()["items"]
    approved = next(e for e in activity if e["event_type"] == "approval.approved")
    assert approved["actor"] == "maintainer" and approved["actor_type"] == "maintainer"
    assert approved["proposal_id"] == proposal_id
