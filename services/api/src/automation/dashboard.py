"""Read models for the Overview, Triage Queue and Activity pages.

Every number here is computed from rows written by the pipeline; nothing is
hard-coded in the frontend or here.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..persistence.models import (
    ActionExecution,
    ActionProposal,
    AuditEvent,
    Issue,
    Repository,
    TriageRun,
)
from ..persistence.time_utils import iso
from . import audit, approvals
from .proposals import serialize_proposal


def _latest_run_ids(session: Session) -> list[int]:
    return [row[0] for row in session.query(func.max(TriageRun.id)).group_by(TriageRun.issue_id).all()]


def _latest_proposal_by_issue(session: Session) -> dict[int, ActionProposal]:
    rows = (
        session.query(ActionProposal)
        .order_by(ActionProposal.id)
        .all()
    )
    out: dict[int, ActionProposal] = {}
    for row in rows:
        out[row.issue_id] = row  # later ids overwrite earlier ones
    return out


def summary(session: Session) -> dict[str, Any]:
    approvals.expire_due(session)
    session.commit()

    latest_ids = _latest_run_ids(session)
    latest_runs: list[TriageRun] = (
        session.query(TriageRun).filter(TriageRun.id.in_(latest_ids)).all() if latest_ids else []
    )
    proposals = _latest_proposal_by_issue(session)

    executions = session.query(ActionExecution).all()
    executed_ok = [e for e in executions if e.status == "executed"]
    executed_failed = [e for e in executions if e.status == "failed"]

    state_counts: dict[str, int] = {}
    for proposal in proposals.values():
        state_counts[proposal.state] = state_counts.get(proposal.state, 0) + 1

    category_distribution = {"Bug": 0, "Feature Request": 0, "Documentation": 0, "Question/Support": 0, "withheld": 0}
    priority_distribution = {"critical": 0, "high": 0, "medium": 0, "low": 0, "unknown": 0}
    for run in latest_runs:
        key = run.predicted_category or "withheld"
        category_distribution[key] = category_distribution.get(key, 0) + 1
        level = run.priority_level or "unknown"
        priority_distribution[level] = priority_distribution.get(level, 0) + 1

    recent = session.query(AuditEvent).order_by(AuditEvent.id.desc()).limit(12).all()
    pending = session.query(ActionProposal).filter(ActionProposal.state == "PENDING").count()
    approved_waiting = session.query(ActionProposal).filter(ActionProposal.state == "APPROVED").count()

    return {
        "totals": {
            "repositories": session.query(Repository).count(),
            "issues": session.query(Issue).count(),
            "issues_analysed": len(latest_runs),
            "triage_runs": session.query(TriageRun).count(),
            "proposals": session.query(ActionProposal).count(),
            "pending_approvals": pending,
            "awaiting_execution": approved_waiting,
            "successful_actions": len(executed_ok),
            "failed_actions": len(executed_failed),
            "skipped_actions": len([e for e in executions if e.status == "skipped_already_applied"]),
            "needs_human_review": len([r for r in latest_runs if r.review_status == "needs_human_review"]),
            "critical_or_high_priority": len([r for r in latest_runs if r.priority_level in ("critical", "high")]),
            "incomplete_issues": len([r for r in latest_runs if not r.completeness_complete]),
            "issues_with_duplicate_hint": len([r for r in latest_runs if r.duplicate_count > 0 and r.analysis.get("duplicates", {}).get("candidates")]),
        },
        "proposal_states": state_counts,
        "category_distribution": category_distribution,
        "priority_distribution": priority_distribution,
        "model_versions": _model_versions(session),
        "recent_activity": [audit.serialize(e) for e in recent],
    }


def _model_versions(session: Session) -> dict[str, int]:
    rows = session.query(TriageRun.model_version, func.count(TriageRun.id)).group_by(TriageRun.model_version).all()
    return {str(version): int(count) for version, count in rows}


def queue(
    session: Session,
    *,
    search: str | None = None,
    category: str | None = None,
    priority: str | None = None,
    review: bool | None = None,
    duplicates: bool | None = None,
    approval: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """The latest triage run per issue, joined with the issue and its newest proposal."""
    approvals.expire_due(session)
    session.commit()

    latest_ids = _latest_run_ids(session)
    runs: list[TriageRun] = session.query(TriageRun).filter(TriageRun.id.in_(latest_ids)).all() if latest_ids else []
    issues = {i.id: i for i in session.query(Issue).all()}
    repos = {r.id: r for r in session.query(Repository).all()}
    proposals = _latest_proposal_by_issue(session)

    items: list[dict[str, Any]] = []
    for run in runs:
        issue = issues.get(run.issue_id)
        if issue is None:
            continue
        repository = repos.get(issue.repository_id)
        proposal = proposals.get(issue.id)
        classification = run.analysis.get("classification", {})
        priority_block = run.analysis.get("priority", {})
        missing = run.analysis.get("missing_information", {})
        candidates = (run.analysis.get("duplicates") or {}).get("candidates", [])
        top_duplicate = candidates[0] if candidates else None
        item = {
            "issue": {
                "id": issue.id,
                "repository": repository.full_name if repository else None,
                "number": issue.number,
                "title": issue.title,
                "html_url": issue.html_url,
                "state": issue.state,
                "labels": list(issue.labels or []),
                "author_login": issue.author_login,
                "github_updated_at": issue.github_updated_at,
                "content_fingerprint": issue.content_fingerprint,
            },
            "triage": {
                "run_id": run.id,
                "created_at": iso(run.created_at),
                "model_version": run.model_version,
                "category": run.predicted_category,
                "candidate_category": run.candidate_category,
                "confidence": run.confidence,
                "threshold": run.threshold,
                "review_status": run.review_status,
                "review_reasons": list(run.review_reasons or []),
                "warnings": list(run.warnings or []),
                "priority_score": run.priority_score,
                "priority_level": run.priority_level,
                "priority_explanation": priority_block.get("explanation"),
                "urgency_score": run.urgency_score,
                "complete": run.completeness_complete,
                "missing_required": [m["field"] for m in missing.get("missing", []) if m.get("severity") == "required"],
                "clarification_questions": missing.get("clarification_questions", []),
                "duplicate_count": run.duplicate_count,
                "top_duplicate": top_duplicate,
                "duplicate_threshold_hint": 0.5,
                "analysis": run.analysis,
                "explanation_summary": classification.get("explanation", {}).get("summary"),
            },
            "approval": {
                "proposal_id": proposal.id if proposal else None,
                "state": proposal.state if proposal else None,
                "action_count": len(proposal.actions) if proposal else 0,
                "approved_count": len([a for a in proposal.actions if a.approved]) if proposal else 0,
                "expires_at": iso(proposal.expires_at) if proposal else None,
            },
        }
        if not _matches(item, search, category, priority, review, duplicates, approval):
            continue
        items.append(item)

    items.sort(key=lambda x: (-(x["triage"]["priority_score"] or 0), x["issue"]["repository"] or "", x["issue"]["number"]))
    total = len(items)
    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": items[offset : offset + limit],
    }


def _matches(
    item: dict[str, Any],
    search: str | None,
    category: str | None,
    priority: str | None,
    review: bool | None,
    duplicates: bool | None,
    approval: str | None,
) -> bool:
    triage = item["triage"]
    issue = item["issue"]
    if search:
        needle = search.strip().lower()
        haystack = f"{issue['repository']}#{issue['number']} {issue['title']} {issue.get('author_login') or ''}".lower()
        if needle and needle not in haystack:
            return False
    if category and category != "all":
        actual = triage["category"] or "withheld"
        if actual != category:
            return False
    if priority and priority != "all" and triage["priority_level"] != priority:
        return False
    if review is not None and (triage["review_status"] == "needs_human_review") != review:
        return False
    if duplicates and triage["duplicate_count"] == 0:
        return False
    if approval and approval != "all":
        state = item["approval"]["state"]
        if approval == "none" and state is not None:
            return False
        if approval != "none" and state != approval:
            return False
    return True


def activity(session: Session, *, limit: int = 50, offset: int = 0, event_type: str | None = None) -> dict[str, Any]:
    query = session.query(AuditEvent)
    if event_type:
        query = query.filter(AuditEvent.event_type == event_type)
    total = query.count()
    rows = query.order_by(AuditEvent.id.desc()).offset(offset).limit(limit).all()
    types = dict(session.query(AuditEvent.event_type, func.count(AuditEvent.id)).group_by(AuditEvent.event_type).all())
    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "event_types": {str(k): int(v) for k, v in types.items()},
        "items": [audit.serialize(e) for e in rows],
    }


def approval_detail(session: Session, proposal: ActionProposal) -> dict[str, Any]:
    payload = serialize_proposal(proposal)
    events = (
        session.query(AuditEvent)
        .filter(AuditEvent.proposal_id == proposal.id)
        .order_by(AuditEvent.id.desc())
        .limit(50)
        .all()
    )
    payload["history"] = [audit.serialize(e) for e in events]
    payload["executable"] = proposal.state in ("APPROVED", "FAILED", "PARTIALLY_EXECUTED")
    return payload
