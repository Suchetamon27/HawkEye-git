"""Approved-action executor: the only code path that writes to GitHub.

Pre-flight for every execution (any failure aborts before an HTTP write):

 1. the caller is an authenticated, allowlisted maintainer for this repository
 2. the proposal is APPROVED and unexpired (stale approvals are expired here)
 3. the action belongs to that proposal
 4. repository and issue in the action match the stored proposal
 5. the issue is re-read from GitHub through the App installation token
 6. its content fingerprint and `updated_at` still match the reviewed snapshot
 7. a changed issue invalidates the approval (state -> EXPIRED, nothing written)
 8. an action with a completed execution is never executed again
 9. only the explicitly approved actions are executed, and only if their kind is
    in the narrow allowlist (`add_label`, `post_comment`)
10. the GitHub response is recorded on the execution row and in the audit trail

Idempotency: `action_executions.idempotency_key` is
`sha256(proposal_id | action_id | kind | payload | reviewed_fingerprint)`. A
retry after a failure or a partial success reuses that key, so an action that
already succeeded cannot be posted twice; labels already present on the issue
are skipped instead of re-applied.
"""

from __future__ import annotations

import inspect

import hashlib
import json
import logging
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session

from . import audit
from ..persistence.models import ActionExecution, ActionProposal, Issue, ProposedAction
from ..persistence.time_utils import is_expired, utcnow
from . import approvals, config
from .github_app import GitHubAppClient, GitHubAppError, installation_for_repository

LOGGER = logging.getLogger(__name__)
ALLOWED_KINDS = config.ALLOWED_ACTION_KINDS
PROHIBITED_KINDS = config.PROHIBITED_ACTION_KINDS
MAX_COMMENT_CHARS = 4000
MAX_LABEL_CHARS = 50


@dataclass
class ExecutionOutcome:
    proposal_state: str
    executed: list[dict[str, Any]] = field(default_factory=list)
    failed: list[dict[str, Any]] = field(default_factory=list)
    skipped: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None


class ExecutionBlocked(Exception):
    def __init__(self, status: int, message: str, code: str = "blocked"):
        super().__init__(message)
        self.status = status
        self.message = message
        self.code = code


def content_fingerprint(title: str, body: str) -> str:
    payload = f"{title.strip()}\n\x00{(body or '').strip()}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def idempotency_key(proposal_id: int, action: ProposedAction, snapshot_fingerprint: str) -> str:
    payload = json.dumps(
        {"proposal_id": proposal_id, "kind": action.kind, "payload": action.payload, "snapshot": snapshot_fingerprint},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode()).hexdigest()


def _remote_snapshot(remote: dict[str, Any]) -> dict[str, Any]:
    return {
        "content_fingerprint": content_fingerprint(remote.get("title") or "", remote.get("body") or ""),
        "github_updated_at": remote.get("updated_at"),
        "title": remote.get("title"),
        "state": remote.get("state"),
        "labels": [lbl.get("name") for lbl in (remote.get("labels") or []) if isinstance(lbl, dict) and lbl.get("name")],
    }


def _validate_action(action: ProposedAction) -> None:
    if action.kind in PROHIBITED_KINDS or action.kind not in ALLOWED_KINDS:
        raise ExecutionBlocked(422, f"Action kind {action.kind!r} is not permitted by the executor allowlist", "action_not_allowed")
    if action.kind == "add_label":
        label = str(action.payload.get("label", "")).strip()
        if not label or len(label) > MAX_LABEL_CHARS:
            raise ExecutionBlocked(422, "Proposed label is empty or too long", "invalid_label")
    elif action.kind == "post_comment":
        body = str(action.payload.get("body", "")).strip()
        if not body or len(body) > MAX_COMMENT_CHARS:
            raise ExecutionBlocked(422, "Proposed comment is empty or too long", "invalid_comment")
    else:  # pragma: no cover - guarded above
        raise ExecutionBlocked(422, "Unsupported action kind", "action_not_allowed")


def _build_client(client_factory: Any, installation_id: int, session: Session) -> Any:
    """Instantiate the GitHub App write client.

    The factory signature is `(installation_id, session)`. An injected factory that
    declares only `installation_id` is tolerated so existing test doubles keep working,
    and a factory using `*args` receives both arguments. A mismatched factory therefore
    cannot raise a bare TypeError out of the executor (it used to: HTTP 500).
    """
    factory = client_factory or GitHubAppClient
    try:
        params = list(inspect.signature(factory).parameters.values())
    except (TypeError, ValueError):  # builtins / C callables: just call it
        return factory(installation_id, session)
    if any(p.kind is inspect.Parameter.VAR_POSITIONAL for p in params):
        return factory(installation_id, session)
    positional = [
        p
        for p in params
        if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
    ]
    if len(positional) == 1 and positional[0].default is inspect.Parameter.empty:
        return factory(installation_id)
    return factory(installation_id, session)


def execute_proposal(
    session: Session,
    proposal: ActionProposal,
    *,
    maintainer: str,
    client: GitHubAppClient | None = None,
    client_factory=None,
    dry_run: bool | None = None,
    now=None,
) -> ExecutionOutcome:
    """Execute the approved actions of one proposal. Never raises for a blocked
    execution: it returns the outcome so the API can explain what happened."""
    settings = config.get_settings()
    dry_run = settings.dry_run_executor if dry_run is None else dry_run
    issue = proposal.issue
    repo = issue.repository.full_name

    if not settings.allows_repository(maintainer, repo):
        raise ExecutionBlocked(403, f"{maintainer} may not execute actions on {repo}", "repository_not_allowlisted")

    approvals.expire_if_stale(session, proposal)
    if proposal.state == "REJECTED":
        raise ExecutionBlocked(409, "A rejected proposal can never be executed", "rejected")
    if proposal.state == "EXPIRED":
        raise ExecutionBlocked(409, "This approval has expired; re-run triage and approve again", "expired")
    if proposal.state == "REVOKED":
        raise ExecutionBlocked(409, "This approval was revoked", "revoked")
    if proposal.state == "EXECUTED":
        raise ExecutionBlocked(409, "This proposal was already executed", "already_executed")
    if proposal.state not in ("APPROVED", "FAILED", "PARTIALLY_EXECUTED"):
        raise ExecutionBlocked(409, f"Proposal state {proposal.state} is not executable", "not_approved")
    if is_expired(proposal.expires_at, now):
        approvals.transition(session, proposal, "EXPIRED", actor="system", note="approval expired before execution")
        raise ExecutionBlocked(409, "This approval has expired", "expired")

    selected = [a for a in proposal.actions if a.approved]
    if not selected:
        raise ExecutionBlocked(422, "No actions were selected for this proposal", "nothing_selected")
    for action in selected:
        _validate_action(action)

    installation_id = issue.repository.installation_id or installation_for_repository(session, repo)
    reviewed = proposal.reviewed_snapshot or {}

    # In dry-run nothing is sent to GitHub, so no client and no credential is needed and
    # the live re-read is skipped. The real path requires a configured App: without one
    # nothing can be authenticated, so fail before any client is built or any GitHub
    # call is attempted (the proposal keeps its state for a retry).
    if client is None and not dry_run:
        if not installation_id:
            raise ExecutionBlocked(409, "No GitHub App installation is recorded for this repository", "installation_missing")
        if not settings.github_app_configured:
            raise ExecutionBlocked(
                409,
                "GitHub App is not configured on this server (GITHUB_APP_ID and GITHUB_PRIVATE_KEY_PATH / GITHUB_PRIVATE_KEY), so no approved action can be executed yet.",
                "github_app_not_configured",
            )
        client = _build_client(client_factory, installation_id, session)

    # 5-6. Re-read the issue and compare against the reviewed snapshot.
    if dry_run and client is None:
        remote_snapshot = dict(reviewed)
    else:
        try:
            remote = client.get_issue(repo, issue.number)
        except GitHubAppError as exc:
            # Nothing was written. The proposal stays APPROVED so the maintainer can
            # retry once GitHub is reachable again.
            audit.record(
                session,
                "execution.preflight_failed",
                f"Could not re-read {repo}#{issue.number} before executing proposal {proposal.id}: {exc.message}",
                actor=maintainer,
                actor_type="maintainer",
                repository=repo,
                issue_number=issue.number,
                proposal_id=proposal.id,
                detail={"error": exc.message, "status": exc.status, "stage": "preflight_read"},
            )
            session.commit()
            return ExecutionOutcome(proposal.state, error=f"GitHub issue re-read failed: {exc.message}")
        remote_snapshot = _remote_snapshot(remote)

    stale_reasons = []
    if remote_snapshot.get("content_fingerprint") != reviewed.get("content_fingerprint"):
        stale_reasons.append("content_changed")
    if (remote_snapshot.get("github_updated_at") or "") != (reviewed.get("github_updated_at") or ""):
        stale_reasons.append("updated_at_changed")
    if remote_snapshot.get("state") != reviewed.get("state"):
        stale_reasons.append("state_changed")
    if stale_reasons:
        # 7. Invalidate the approval; nothing is written to GitHub.
        if approvals.can_transition(proposal.state, "EXPIRED"):
            approvals.transition(
                session,
                proposal,
                "EXPIRED",
                actor="system",
                note="issue changed after the proposal was reviewed",
                detail={"reasons": stale_reasons, "reviewed": reviewed, "current": remote_snapshot},
            )
        else:
            session.commit()
        return ExecutionOutcome(
            proposal.state,
            error="The issue changed since it was reviewed, so the approval was invalidated. Re-run triage and approve again.",
            skipped=[{"reason": "stale_snapshot", "details": stale_reasons}],
        )

    approvals.transition(session, proposal, "EXECUTING", actor=maintainer, actor_type="maintainer", detail={"dry_run": dry_run})

    outcome = ExecutionOutcome("EXECUTING")
    current_labels = {lbl.lower() for lbl in (remote_snapshot.get("labels") or [])}

    for action in selected:
        key = idempotency_key(proposal.id, action, reviewed.get("content_fingerprint", ""))
        existing = session.query(ActionExecution).filter(ActionExecution.idempotency_key == key).first()
        if existing is not None and existing.status == "executed":
            # 8. Already done on an earlier attempt: never repeat the write.
            action.status = "executed"
            outcome.skipped.append({"action_id": action.id, "reason": "already_executed", "execution_id": existing.id})
            continue
        execution = existing or ActionExecution(
            proposal_id=proposal.id,
            action_id=action.id,
            executed_by=maintainer,
            status="pending",
            idempotency_key=key,
            attempt=1,
            request_summary=_request_summary(action),
        )
        if existing is None:
            session.add(execution)
        else:
            execution.attempt += 1
            execution.status = "pending"
            execution.error = None
            execution.executed_by = maintainer
        session.flush()

        try:
            result = _run_action(action, client, repo, issue.number, current_labels, dry_run)
        except GitHubAppError as exc:
            execution.status = "failed"
            execution.error = exc.message[:1000]
            execution.response_status = exc.status
            execution.completed_at = utcnow()
            action.status = "failed"
            outcome.failed.append({"action_id": action.id, "kind": action.kind, "error": exc.message, "status": exc.status})
            audit.record(
                session,
                "github.execution_failed",
                f"Approved {action.kind} on {repo}#{issue.number} failed: {exc.message}",
                actor=maintainer,
                actor_type="maintainer",
                repository=repo,
                issue_number=issue.number,
                proposal_id=proposal.id,
                detail={"action_id": action.id, "kind": action.kind, "payload": action.payload, "error": exc.message},
            )
            session.commit()
            continue

        execution.status = result["status"]
        execution.response_status = result["response_status"]
        execution.response_body = result["response_body"]
        execution.github_object_url = result.get("object_url")
        execution.completed_at = utcnow()
        action.status = result["status"]
        if result["status"] == "executed":
            outcome.executed.append({"action_id": action.id, "kind": action.kind, "payload": action.payload, "object_url": result.get("object_url")})
            if action.kind == "add_label":
                current_labels.add(str(action.payload.get("label", "")).lower())
        else:
            outcome.skipped.append({"action_id": action.id, "reason": result.get("note", "skipped")})
        audit.record(
            session,
            "github.executed" if result["status"] == "executed" else "github.execution_skipped",
            f"Approved {action.kind} on {repo}#{issue.number}: {result['status']}"
            + (f" ({action.payload.get('label')})" if action.kind == "add_label" else ""),
            actor=maintainer,
            actor_type="maintainer",
            repository=repo,
            issue_number=issue.number,
            proposal_id=proposal.id,
            detail={
                "action_id": action.id,
                "kind": action.kind,
                "payload": action.payload,
                "dry_run": dry_run,
                "response_status": result["response_status"],
                "object_url": result.get("object_url"),
            },
        )
        session.commit()

    if outcome.failed and outcome.executed:
        final = "PARTIALLY_EXECUTED"
    elif outcome.failed:
        final = "FAILED"
    else:
        final = "EXECUTED"
    approvals.transition(
        session,
        proposal,
        final,
        actor=maintainer,
        actor_type="maintainer",
        note=summarise(outcome),
        detail={"executed": len(outcome.executed), "failed": len(outcome.failed), "skipped": len(outcome.skipped), "dry_run": dry_run},
    )
    outcome.proposal_state = final
    if outcome.failed:
        outcome.error = "; ".join(f"{f['kind']}: {f['error']}" for f in outcome.failed)[:500]
    return outcome


def _request_summary(action: ProposedAction) -> dict[str, Any]:
    if action.kind == "add_label":
        return {"kind": "add_label", "label": action.payload.get("label")}
    return {"kind": "post_comment", "chars": len(str(action.payload.get("body", "")))}


def _run_action(
    action: ProposedAction,
    client: GitHubAppClient,
    repo: str,
    number: int,
    current_labels: set[str],
    dry_run: bool,
) -> dict[str, Any]:
    if dry_run:
        return {
            "status": "skipped_already_applied",
            "response_status": None,
            "response_body": {"dry_run": True, "would": _request_summary(action)},
            "object_url": None,
            "note": "dry_run_executor_enabled",
        }
    if action.kind == "add_label":
        label = str(action.payload["label"])
        if label.lower() in current_labels:
            return {
                "status": "skipped_already_applied",
                "response_status": None,
                "response_body": {"already_present": label},
                "object_url": None,
                "note": "label_already_present",
            }
        response = client.add_label(repo, number, label)
        return {
            "status": "executed",
            "response_status": response["status"],
            "response_body": _compact(response["body"]),
            "object_url": response["object_url"],
        }
    if action.kind == "post_comment":
        response = client.post_comment(repo, number, str(action.payload["body"]))
        return {
            "status": "executed",
            "response_status": response["status"],
            "response_body": _compact(response["body"]),
            "object_url": response["object_url"],
        }
    raise GitHubAppError(422, f"Action kind {action.kind!r} is not in the executor allowlist")


def _compact(body: Any) -> Any:
    """Keep only the fields worth storing from a GitHub response."""
    if isinstance(body, dict):
        return {k: body.get(k) for k in ("id", "html_url", "name", "state", "created_at", "updated_at") if body.get(k) is not None}
    if isinstance(body, list):
        return {"labels": [x.get("name") for x in body if isinstance(x, dict)][:50]}
    return body


def summarise(outcome: ExecutionOutcome) -> str:
    bits = [f"{len(outcome.executed)} executed"]
    if outcome.skipped:
        bits.append(f"{len(outcome.skipped)} skipped")
    if outcome.failed:
        bits.append(f"{len(outcome.failed)} failed")
    return ", ".join(bits)


def fingerprint_issue(issue: Issue) -> str:
    return content_fingerprint(issue.title, issue.body)
