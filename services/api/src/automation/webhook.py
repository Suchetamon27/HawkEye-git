"""GitHub webhook verification, delivery deduplication and event parsing.

Order of checks (each one is a distinct, audited outcome):

1. `X-Hub-Signature-256` HMAC-SHA256 over the raw body, constant-time compared.
2. `X-GitHub-Delivery` de-duplication (unique key in `webhook_deliveries`).
3. Event/action allowlist: only `issues` opened/edited/reopened are processed;
   pull-request events are ignored and recorded as such.
"""

from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..persistence.models import WebhookDelivery
from ..persistence.time_utils import utcnow
from . import audit, config

SIGNATURE_HEADER = "X-Hub-Signature-256"
DELIVERY_HEADER = "X-GitHub-Delivery"
EVENT_HEADER = "X-GitHub-Event"
SUPPORTED_EVENT = "issues"
SUPPORTED_ACTIONS = frozenset({"opened", "edited", "reopened"})
MAX_BODY_BYTES = 2_000_000


@dataclass
class WebhookOutcome:
    status: str  # accepted | ignored | duplicate | rejected
    http_status: int
    detail: str
    delivery_id: str | None = None
    delivery: WebhookDelivery | None = None
    payload: dict[str, Any] | None = None


def sign(body: bytes, secret: str) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def verify_signature(body: bytes, header: str | None, secret: str | None) -> tuple[bool, str]:
    if not secret:
        return False, "webhook_secret_not_configured"
    if not header:
        return False, "missing_signature_header"
    if not header.startswith("sha256="):
        return False, "malformed_signature_header"
    expected = sign(body, secret)
    if not hmac.compare_digest(expected, header.strip()):
        return False, "signature_mismatch"
    return True, "ok"


def _record_delivery(
    session: Session,
    *,
    delivery_id: str,
    event: str,
    action: str | None,
    payload: dict[str, Any] | None,
    body: bytes,
    signature_ok: bool,
    signature_header: str | None,
    status: str,
    detail: str,
) -> WebhookDelivery:
    payload = payload or {}
    issue = payload.get("issue") if isinstance(payload.get("issue"), dict) else {}
    repository = (payload.get("repository") or {}).get("full_name") if isinstance(payload.get("repository"), dict) else None
    row = WebhookDelivery(
        delivery_id=delivery_id,
        event=event or "unknown",
        action=action,
        installation_id=((payload.get("installation") or {}).get("id") if isinstance(payload.get("installation"), dict) else None),
        repository_full_name=(repository or "").lower() or None,
        sender_login=((payload.get("sender") or {}).get("login") if isinstance(payload.get("sender"), dict) else None),
        issue_number=issue.get("number") if isinstance(issue.get("number"), int) else None,
        payload_sha256=hashlib.sha256(body).hexdigest(),
        payload_size=len(body),
        signature_verified=signature_ok,
        status=status,
        outcome_detail=detail,
        signature_header="present" if signature_header else "absent",
        processed_at=utcnow() if status in ("processed", "ignored", "duplicate", "rejected") else None,
    )
    session.add(row)
    session.flush()
    return row


def handle_delivery(
    session: Session,
    *,
    body: bytes,
    headers: dict[str, str],
    payload: dict[str, Any] | None,
    request_ip: str | None = None,
) -> WebhookOutcome:
    """Verify and register one delivery. Does not run triage (see webhook_router)."""
    settings = config.get_settings()
    lowered = {k.lower(): v for k, v in headers.items()}
    delivery_id = (lowered.get(DELIVERY_HEADER.lower()) or "").strip()
    event = (lowered.get(EVENT_HEADER.lower()) or "").strip()
    signature = lowered.get(SIGNATURE_HEADER.lower())
    action = payload.get("action") if isinstance(payload, dict) else None

    if len(body) > MAX_BODY_BYTES:
        return WebhookOutcome("rejected", 413, "payload_too_large", delivery_id or None)

    ok, reason = verify_signature(body, signature, settings.github_webhook_secret)
    if not ok:
        # An unverifiable delivery is never processed, and the raw body is not trusted
        # enough to key a unique row on: record it only when a delivery id exists.
        if delivery_id:
            exists = session.query(WebhookDelivery).filter(WebhookDelivery.delivery_id == delivery_id).first()
            if exists is None:
                _record_delivery(
                    session,
                    delivery_id=delivery_id,
                    event=event,
                    action=action,
                    payload=payload,
                    body=body,
                    signature_ok=False,
                    signature_header=signature,
                    status="rejected",
                    detail=reason,
                )
                audit.record(
                    session,
                    "webhook.signature_rejected",
                    f"Rejected a {event or 'unknown'} delivery: {reason}",
                    delivery_id=delivery_id,
                    detail={"reason": reason, "event": event},
                    request_ip=request_ip,
                )
                session.commit()
        return WebhookOutcome("rejected", 401, reason, delivery_id or None)

    if not delivery_id:
        return WebhookOutcome("rejected", 400, "missing_delivery_id")

    existing = session.query(WebhookDelivery).filter(WebhookDelivery.delivery_id == delivery_id).first()
    if existing is not None:
        audit.record(
            session,
            "webhook.duplicate_ignored",
            f"Delivery {delivery_id} was already recorded (status {existing.status}); skipped",
            delivery_id=delivery_id,
            detail={"original_status": existing.status, "event": existing.event},
            request_ip=request_ip,
        )
        session.commit()
        return WebhookOutcome("duplicate", 200, "duplicate_delivery", delivery_id, existing, payload)

    if event != SUPPORTED_EVENT:
        row = _register_new(session, delivery_id, event, action, payload, body, signature, "ignored", f"event_{event or 'unknown'}_ignored")
        audit.record(
            session,
            "webhook.ignored",
            f"Ignored X-GitHub-Event={event or 'unknown'} (only 'issues' is processed)",
            delivery_id=delivery_id,
            detail={"event": event},
            request_ip=request_ip,
        )
        session.commit()
        return WebhookOutcome("ignored", 202, "event_ignored", delivery_id, row, payload)

    if isinstance(payload, dict) and payload.get("issue", {}).get("pull_request") is not None:
        row = _register_new(session, delivery_id, event, action, payload, body, signature, "ignored", "pull_request_ignored")
        audit.record(
            session,
            "webhook.ignored",
            "Ignored a pull-request event",
            delivery_id=delivery_id,
            detail={"event": event, "action": action},
            request_ip=request_ip,
        )
        session.commit()
        return WebhookOutcome("ignored", 202, "pull_request_ignored", delivery_id, row, payload)

    if action not in SUPPORTED_ACTIONS:
        row = _register_new(session, delivery_id, event, action, payload, body, signature, "ignored", f"action_{action or 'unknown'}_ignored")
        audit.record(
            session,
            "webhook.ignored",
            f"Ignored issues.{action} (only opened/edited/reopened are processed)",
            delivery_id=delivery_id,
            detail={"action": action},
            request_ip=request_ip,
        )
        session.commit()
        return WebhookOutcome("ignored", 202, "action_ignored", delivery_id, row, payload)

    row = _register_new(session, delivery_id, event, action, payload, body, signature, "received", "queued_for_processing")
    session.commit()
    return WebhookOutcome("accepted", 200, "accepted", delivery_id, row, payload)


def _register_new(
    session: Session,
    delivery_id: str,
    event: str,
    action: str | None,
    payload: dict[str, Any] | None,
    body: bytes,
    signature: str | None,
    status: str,
    detail: str,
) -> WebhookDelivery:
    """Insert the delivery row; a concurrent duplicate loses the unique race."""
    try:
        row = _record_delivery(
            session,
            delivery_id=delivery_id,
            event=event,
            action=action,
            payload=payload,
            body=body,
            signature_ok=True,
            signature_header=signature,
            status=status,
            detail=detail,
        )
        session.commit()
        return row
    except IntegrityError:
        session.rollback()
        existing = session.query(WebhookDelivery).filter(WebhookDelivery.delivery_id == delivery_id).first()
        assert existing is not None
        return existing


def parse_issue_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Extract the fields the processor needs, rejecting anything that is not an issue."""
    issue = payload.get("issue")
    repo = payload.get("repository")
    if not isinstance(issue, dict) or not isinstance(repo, dict):
        raise ValueError("payload is not an issue event")
    if issue.get("pull_request") is not None:
        raise ValueError("payload describes a pull request")
    full_name = str(repo.get("full_name") or "").lower()
    number = issue.get("number")
    if not full_name or "/" not in full_name or not isinstance(number, int) or number < 1:
        raise ValueError("payload is missing repository.full_name or issue.number")
    installation = payload.get("installation")
    return {
        "repository": full_name,
        "repository_id": repo.get("id"),
        "repository_private": bool(repo.get("private")),
        "number": number,
        "github_id": issue.get("id"),
        "title": (issue.get("title") or "")[:512],
        "body": issue.get("body") or "",
        "author_login": ((issue.get("user") or {}).get("login") if isinstance(issue.get("user"), dict) else None),
        "state": issue.get("state") or "open",
        "html_url": issue.get("html_url") or f"https://github.com/{full_name}/issues/{number}",
        "labels": [lbl.get("name") for lbl in (issue.get("labels") or []) if isinstance(lbl, dict) and lbl.get("name")],
        "github_updated_at": issue.get("updated_at"),
        "action": payload.get("action"),
        "installation_id": (installation or {}).get("id") if isinstance(installation, dict) else None,
        "sender_login": ((payload.get("sender") or {}).get("login") if isinstance(payload.get("sender"), dict) else None),
    }
