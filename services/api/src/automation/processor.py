"""Webhook event processor: issue event -> triage -> persistence -> proposal.

It calls the *existing* triage code path (`main.run_triage` -> calibrated
LinearSVC artifact, review policy, urgency rules, completeness checks, TF-IDF
duplicate index). Nothing in the ML layer is reimplemented or retrained here.

Order of work for one delivery:

1. parse and validate the issue payload (repository, number, title, body)
2. upsert the repository and the issue, with a content fingerprint snapshot
3. run triage through the existing engine
4. add the deterministic priority, clarification questions and optional LLM help
5. store the triage run with the model version and the full analysis
6. build a PENDING proposal of allowlisted actions (never executed here)
"""

from __future__ import annotations

import logging
from typing import Any, Callable

from sqlalchemy.orm import Session

from ..persistence.models import ActionProposal, Issue, Repository, TriageRun, WebhookDelivery
from ..persistence.time_utils import utcnow
from . import audit, config, llm
from .executor import content_fingerprint
from .proposals import create_proposal
from .webhook import parse_issue_payload

LOGGER = logging.getLogger(__name__)


class ProcessingError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def _upsert_repository(
    session: Session,
    *,
    full_name: str,
    github_id: int | None,
    installation_id: int | None,
) -> Repository:
    repo = session.query(Repository).filter(Repository.full_name == full_name.lower()).first()
    if repo is None:
        repo = Repository(full_name=full_name.lower(), github_id=github_id, installation_id=installation_id)
        session.add(repo)
        session.flush()
        return repo
    if installation_id and repo.installation_id != installation_id:
        repo.installation_id = installation_id
    if github_id and repo.github_id != github_id:
        repo.github_id = github_id
    return repo


def _upsert_issue(session: Session, repository: Repository, fields: dict[str, Any], *, event_action: str | None) -> tuple[Issue, bool]:
    issue = (
        session.query(Issue)
        .filter(Issue.repository_id == repository.id)
        .filter(Issue.number == fields["number"])
        .first()
    )
    fingerprint = content_fingerprint(fields["title"], fields["body"])
    now = utcnow()
    if issue is None:
        issue = Issue(
            repository_id=repository.id,
            number=fields["number"],
            github_id=fields.get("github_id"),
            title=fields["title"],
            body=fields["body"],
            author_login=fields.get("author_login"),
            state=fields.get("state") or "open",
            html_url=fields["html_url"],
            labels=list(fields.get("labels") or []),
            content_fingerprint=fingerprint,
            github_updated_at=fields.get("github_updated_at"),
            last_event=event_action,
            last_event_at=now,
        )
        session.add(issue)
        session.flush()
        return issue, True
    issue.github_id = fields.get("github_id") or issue.github_id
    issue.title = fields["title"]
    issue.body = fields["body"]
    issue.author_login = fields.get("author_login") or issue.author_login
    issue.state = fields.get("state") or issue.state
    issue.html_url = fields["html_url"]
    issue.labels = list(fields.get("labels") or [])
    issue.content_fingerprint = fingerprint
    issue.github_updated_at = fields.get("github_updated_at")
    issue.last_event = event_action
    issue.last_event_at = now
    return issue, False


def build_analysis(
    *,
    triage_result: dict[str, Any],
    title: str,
    body: str,
    category_hint: str | None,
) -> dict[str, Any]:
    """Augment the existing triage payload with priority, questions and (optionally) LLM help."""
    from ..triage.clarification import build_questions
    from ..triage.priority import score_priority

    classification = triage_result.get("classification", {})
    candidate = classification.get("candidate_category") or category_hint or "Bug"
    urgency = triage_result.get("urgency", {})
    priority = score_priority(title, body, candidate, urgency=urgency)
    questions = build_questions(triage_result.get("missing_information", {}))
    missing = triage_result.setdefault("missing_information", {})
    missing["clarification_questions"] = questions

    llm_result = (
        llm.assist(title, body, missing_questions=questions, category=candidate)
        if llm.enabled()
        else {"enabled": False, "used": False, "summary": None, "clarification_message": None, "error": "llm_disabled"}
    )
    analysis = dict(triage_result)
    analysis["priority"] = priority
    analysis["llm"] = llm_result
    analysis["intelligence"] = {
        "category_source": "calibrated_linear_svc_artifact",
        "priority_method": priority["method"],
        "priority_is_ml_model": False,
        "clarification_questions": len(questions),
        "llm_used": bool(llm_result.get("used")),
    }
    return analysis


def process_issue_event(
    session: Session,
    delivery: WebhookDelivery,
    payload: dict[str, Any],
    *,
    triage_runner: Callable[..., dict[str, Any]],
    label_client_factory: Callable[[int], Any] | None = None,
    create_proposal_for_run: bool = True,
) -> dict[str, Any]:
    """Run the full pipeline for one accepted `issues` delivery.

    `triage_runner` is `main.run_triage`-compatible; the router passes it in so
    this module never imports the FastAPI app (no circular import).
    """
    try:
        fields = parse_issue_payload(payload)
    except ValueError as exc:
        delivery.status = "ignored"
        delivery.outcome_detail = f"invalid_payload: {exc}"
        delivery.processed_at = utcnow()
        audit.record(session, "webhook.invalid_payload", f"Ignored delivery {delivery.delivery_id}: {exc}", delivery_id=delivery.delivery_id)
        session.commit()
        return {"status": "ignored", "reason": str(exc)}

    settings = config.get_settings()
    if settings.allowed_installations and fields.get("installation_id") not in settings.allowed_installations:
        delivery.status = "rejected"
        delivery.outcome_detail = "installation_not_allowlisted"
        delivery.processed_at = utcnow()
        audit.record(
            session,
            "webhook.installation_rejected",
            f"Rejected delivery {delivery.delivery_id}: installation {fields.get('installation_id')} is not allowlisted",
            delivery_id=delivery.delivery_id,
            detail={"installation_id": fields.get("installation_id")},
        )
        session.commit()
        return {"status": "rejected", "reason": "installation_not_allowlisted"}

    if fields.get("repository_private"):
        delivery.status = "ignored"
        delivery.outcome_detail = "private_repository"
        delivery.processed_at = utcnow()
        audit.record(
            session,
            "webhook.private_repository_ignored",
            f"Ignored a delivery from private repository {fields['repository']}",
            delivery_id=delivery.delivery_id,
        )
        session.commit()
        return {"status": "ignored", "reason": "private_repository"}

    repo = _upsert_repository(
        session,
        full_name=fields["repository"],
        github_id=fields.get("repository_id"),
        installation_id=fields.get("installation_id"),
    )
    issue, created = _upsert_issue(session, repo, fields, event_action=fields.get("action"))
    repo.last_synced_at = utcnow()
    session.flush()
    audit.record(
        session,
        "issue.received",
        f"{'Created' if created else 'Updated'} {repo.full_name}#{issue.number} from issues.{fields.get('action')}",
        actor=fields.get("sender_login"),
        actor_type="github",
        repository=repo.full_name,
        issue_number=issue.number,
        delivery_id=delivery.delivery_id,
        detail={"action": fields.get("action"), "labels": fields.get("labels"), "fingerprint": issue.content_fingerprint},
    )

    try:
        triage_result = triage_runner(title=issue.title, body=issue.body, repo=repo.full_name, issue_number=issue.number)
    except Exception as exc:  # noqa: BLE001 - a model failure must be recorded, not swallowed
        delivery.status = "failed"
        delivery.outcome_detail = f"triage_failed: {exc}"
        delivery.processed_at = utcnow()
        audit.record(
            session,
            "triage.failed",
            f"Triage failed for {repo.full_name}#{issue.number}: {exc}",
            repository=repo.full_name,
            issue_number=issue.number,
            delivery_id=delivery.delivery_id,
            detail={"error": str(exc)[:300]},
        )
        session.commit()
        raise ProcessingError(503, f"triage failed: {exc}") from exc

    analysis = build_analysis(
        triage_result=triage_result,
        title=issue.title,
        body=issue.body,
        category_hint=fields.get("labels") and (fields["labels"][0] if fields.get("labels") else None),
    )
    classification = analysis["classification"]
    priority = analysis["priority"]
    run = TriageRun(
        issue_id=issue.id,
        delivery_id=delivery.delivery_id,
        model_version=analysis.get("model_version", "unknown"),
        content_fingerprint=issue.content_fingerprint,
        predicted_category=classification.get("category"),
        candidate_category=classification.get("candidate_category") or "unknown",
        confidence=float(classification.get("confidence", 0.0)),
        threshold=float(classification.get("threshold", 0.0)),
        review_status=classification.get("review_status", "needs_human_review"),
        review_reasons=list(classification.get("review_reasons") or []),
        warnings=list(classification.get("warnings") or []),
        priority_score=priority.get("score"),
        priority_level=priority.get("recommended_priority"),
        urgency_score=float(analysis.get("urgency", {}).get("score", 0.0)),
        duplicate_count=len(analysis.get("duplicates", {}).get("candidates") or []),
        completeness_complete=bool(analysis.get("missing_information", {}).get("complete")),
        analysis=analysis,
    )
    session.add(run)
    session.flush()
    audit.record(
        session,
        "triage.completed",
        f"Triage run {run.id} for {repo.full_name}#{issue.number}: candidate {run.candidate_category} "
        f"({run.confidence:.3f}), priority {run.priority_level}",
        repository=repo.full_name,
        issue_number=issue.number,
        proposal_id=None,
        delivery_id=delivery.delivery_id,
        detail={
            "model_version": run.model_version,
            "review_status": run.review_status,
            "review_reasons": run.review_reasons,
            "priority": priority.get("score"),
            "duplicates": run.duplicate_count,
            "complete": run.completeness_complete,
        },
    )
    session.commit()

    proposal: ActionProposal | None = None
    if create_proposal_for_run:
        client = None
        if label_client_factory is not None and fields.get("installation_id"):
            try:
                client = label_client_factory(fields["installation_id"])
            except Exception as exc:  # noqa: BLE001 - no App client means no verified labels
                LOGGER.info("No GitHub App client for proposal generation: %s", exc)
        proposal = create_proposal(
            session,
            issue=issue,
            run=run,
            analysis=analysis,
            label_client=client,
            actor="system",
        )

    delivery.status = "processed"
    delivery.outcome_detail = f"triage_run={run.id}" + (f", proposal={proposal.id}" if proposal else "")
    delivery.processed_at = utcnow()
    session.commit()
    return {
        "status": "processed",
        "issue_id": issue.id,
        "issue": f"{repo.full_name}#{issue.number}",
        "triage_run_id": run.id,
        "proposal_id": proposal.id if proposal else None,
        "model_version": run.model_version,
        "proposal_state": proposal.state if proposal else None,
        "actions": len(proposal.actions) if proposal else 0,
    }
