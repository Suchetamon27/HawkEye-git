"""Backend-enforced approval state machine.

    PENDING ──approve──▶ APPROVED ──execute──▶ EXECUTING ──▶ EXECUTED
       │                    │                     ├────────▶ FAILED ──retry──▶ EXECUTING
       ├─reject──▶ REJECTED │                     └────────▶ PARTIALLY_EXECUTED ──retry──▶ EXECUTING
       ├─revoke──▶ REVOKED  ├─revoke──▶ REVOKED
       └─expiry──▶ EXPIRED  └─expiry──▶ EXPIRED

`REJECTED`, `EXPIRED` and `REVOKED` are terminal: nothing can move them back
into an executable state, and the executor refuses anything that is not
`APPROVED`. Every transition writes an audit row.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from ..persistence.models import ActionProposal, MaintainerFeedback
from ..persistence.time_utils import is_expired, utcnow
from . import audit

STATES = (
    "PENDING",
    "APPROVED",
    "REJECTED",
    "EXECUTING",
    "EXECUTED",
    "FAILED",
    "PARTIALLY_EXECUTED",
    "EXPIRED",
    "REVOKED",
)
TERMINAL = frozenset({"REJECTED", "EXECUTED", "EXPIRED", "REVOKED"})
EXECUTABLE = "APPROVED"
ALLOWED: dict[str, frozenset[str]] = {
    "PENDING": frozenset({"APPROVED", "REJECTED", "REVOKED", "EXPIRED"}),
    "APPROVED": frozenset({"EXECUTING", "REVOKED", "EXPIRED"}),
    "EXECUTING": frozenset({"EXECUTED", "FAILED", "PARTIALLY_EXECUTED"}),
    "FAILED": frozenset({"EXECUTING", "EXPIRED", "REVOKED"}),
    "PARTIALLY_EXECUTED": frozenset({"EXECUTING", "EXPIRED"}),
    "REJECTED": frozenset(),
    "EXECUTED": frozenset(),
    "EXPIRED": frozenset(),
    "REVOKED": frozenset(),
}


class TransitionError(Exception):
    def __init__(self, status: int, message: str, code: str = "invalid_transition"):
        super().__init__(message)
        self.status = status
        self.message = message
        self.code = code


def can_transition(current: str, target: str) -> bool:
    return target in ALLOWED.get(current, frozenset())


def transition(
    session: Session,
    proposal: ActionProposal,
    target: str,
    *,
    actor: str | None = None,
    actor_type: str = "system",
    note: str | None = None,
    detail: dict[str, Any] | None = None,
    commit: bool = True,
) -> ActionProposal:
    if target not in STATES:
        raise TransitionError(400, f"Unknown proposal state {target!r}", "unknown_state")
    current = proposal.state
    if not can_transition(current, target):
        raise TransitionError(409, f"Proposal {proposal.id} cannot go from {current} to {target}", "invalid_transition")
    proposal.state = target
    proposal.updated_at = utcnow()
    if target in ("APPROVED", "REJECTED", "REVOKED"):
        proposal.decided_by = actor
        proposal.decided_at = utcnow()
        if note:
            proposal.decision_note = note[:1000]
    if target == "EXECUTING":
        proposal.execution_started_at = utcnow()
    if target in ("EXECUTED", "FAILED", "PARTIALLY_EXECUTED"):
        proposal.execution_finished_at = utcnow()
    issue = proposal.issue
    audit.record(
        session,
        f"approval.{target.lower()}",
        f"Proposal {proposal.id} ({issue.repository.full_name}#{issue.number}) moved {current} -> {target}"
        + (f" by {actor}" if actor else ""),
        actor=actor,
        actor_type=actor_type,
        repository=issue.repository.full_name,
        issue_number=issue.number,
        proposal_id=proposal.id,
        detail={"from": current, "to": target, "note": note, **(detail or {})},
    )
    if commit:
        session.commit()
    return proposal


def expire_if_stale(session: Session, proposal: ActionProposal) -> ActionProposal:
    """Move an unexecuted proposal to EXPIRED once its TTL has passed."""
    if proposal.state in ("PENDING", "APPROVED", "FAILED", "PARTIALLY_EXECUTED") and is_expired(proposal.expires_at):
        return transition(
            session,
            proposal,
            "EXPIRED",
            actor="system",
            note="proposal TTL elapsed",
            detail={"expires_at": str(proposal.expires_at)},
        )
    return proposal


def expire_due(session: Session, *, limit: int = 200) -> int:
    """Sweep expired proposals (called on list/detail reads and by the executor)."""
    rows = (
        session.query(ActionProposal)
        .filter(ActionProposal.state.in_(("PENDING", "APPROVED", "FAILED", "PARTIALLY_EXECUTED")))
        .order_by(ActionProposal.id)
        .limit(limit)
        .all()
    )
    changed = 0
    for proposal in rows:
        if is_expired(proposal.expires_at):
            expire_if_stale(session, proposal)
            changed += 1
    return changed


def reject(session: Session, proposal: ActionProposal, *, maintainer: str, note: str | None = None) -> ActionProposal:
    """Reject the whole proposal. A rejected proposal can never be executed."""
    expire_if_stale(session, proposal)
    for action in proposal.actions:
        action.approved = False
        action.status = "rejected"
    return transition(session, proposal, "REJECTED", actor=maintainer, actor_type="maintainer", note=note or "rejected by maintainer")


def revoke(session: Session, proposal: ActionProposal, *, maintainer: str, note: str | None = None) -> ActionProposal:
    expire_if_stale(session, proposal)
    for action in proposal.actions:
        if action.status == "approved":
            action.status = "revoked"
        action.approved = False
    return transition(session, proposal, "REVOKED", actor=maintainer, actor_type="maintainer", note=note or "approval revoked")


def record_feedback(
    session: Session,
    proposal: ActionProposal,
    *,
    maintainer: str,
    field: str,
    predicted: str | None,
    corrected: str | None,
    note: str | None = None,
) -> MaintainerFeedback:
    """Capture a maintainer correction (category override, duplicate confirmation, ...)."""
    row = MaintainerFeedback(
        issue_id=proposal.issue_id,
        proposal_id=proposal.id,
        maintainer=maintainer,
        field=field[:64],
        predicted=(predicted or "")[:64] or None,
        corrected=(corrected or "")[:64] or None,
        note=(note or "")[:1000] or None,
    )
    session.add(row)
    audit.record(
        session,
        "maintainer.feedback",
        f"{maintainer} recorded {field} feedback on {proposal.issue.repository.full_name}#{proposal.issue.number}",
        actor=maintainer,
        actor_type="maintainer",
        repository=proposal.issue.repository.full_name,
        issue_number=proposal.issue.number,
        proposal_id=proposal.id,
        detail={"field": field, "predicted": predicted, "corrected": corrected, "note": note},
    )
    session.commit()
    return row
