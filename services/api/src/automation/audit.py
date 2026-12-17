"""Append-only audit trail. Every webhook outcome, triage run, decision and
GitHub mutation writes a row here; the Activity page and `/activity` endpoint
read it back.

Redaction happens on write: token-like keys are replaced before the detail is
persisted, so an audit row can never become the place a secret leaks.
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy.orm import Session

from ..persistence.models import AuditEvent

SENSITIVE_KEY = re.compile(r"(secret|token|password|passwd|authorization|cookie|api[_-]?key|private[_-]?key|signature)", re.I)
PAYLOAD_LIMIT = 4000  # characters of JSON kept per audit row
MAX_DEPTH = 4


def redact(value: Any, _depth: int = 0) -> Any:
    if _depth > MAX_DEPTH:
        return "…"
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            out[str(k)] = "[redacted]" if SENSITIVE_KEY.search(str(k)) else redact(v, _depth + 1)
        return out
    if isinstance(value, (list, tuple)):
        return [redact(v, _depth + 1) for v in value[:50]]
    if isinstance(value, str):
        return value if len(value) <= PAYLOAD_LIMIT else value[:PAYLOAD_LIMIT] + "…"
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return str(value)[:200]


def record(
    session: Session,
    event_type: str,
    summary: str,
    *,
    actor: str | None = None,
    actor_type: str = "system",
    repository: str | None = None,
    issue_number: int | None = None,
    proposal_id: int | None = None,
    delivery_id: str | None = None,
    detail: dict[str, Any] | None = None,
    request_ip: str | None = None,
    user_agent: str | None = None,
) -> AuditEvent:
    event = AuditEvent(
        event_type=event_type,
        summary=summary[:500],
        actor=actor,
        actor_type=actor_type,
        repository=(repository or None) and repository.lower(),
        issue_number=issue_number,
        proposal_id=proposal_id,
        delivery_id=delivery_id,
        detail=redact(detail or {}),
        request_ip=request_ip,
        user_agent=(user_agent or None) and user_agent[:300],
    )
    session.add(event)
    return event


def serialize(event: AuditEvent) -> dict[str, Any]:
    from ..persistence.time_utils import iso

    return {
        "id": event.id,
        "at": iso(event.at),
        "event_type": event.event_type,
        "actor": event.actor,
        "actor_type": event.actor_type,
        "repository": event.repository,
        "issue_number": event.issue_number,
        "proposal_id": event.proposal_id,
        "delivery_id": event.delivery_id,
        "summary": event.summary,
        "detail": event.detail,
    }
