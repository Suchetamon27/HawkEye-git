"""Turn a triage result into an actionable proposal.

A proposal is a *recommendation set*. Nothing here touches GitHub: labels are
only proposed after they have been validated against the repository's real label
list, comments are rendered from templates, and every action carries the
rationale that produced it.

Narrow allowlist by design - only two action kinds exist:

* `add_label`   - a category label, or a priority label when the repository defines one.
* `post_comment`- a triage summary comment, or a request for missing information.

Closing, assigning, marking duplicates and every other mutation are not
representable in this schema.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from . import audit
from ..persistence.models import ActionProposal, Issue, ProposedAction, TriageRun
from ..persistence.time_utils import utcnow
from . import labels as label_rules
from . import config
from .auth import Session

ALLOWED_KINDS = config.ALLOWED_ACTION_KINDS

# Categories whose label may be proposed without human classification review.
# Question/Support is never auto-proposed: the model has not learned it
# (test F1 0.0, Frappe transfer 0/141), so its category label needs a human.
AUTO_LABEL_REVIEW_EXEMPT: frozenset[str] = frozenset()
MAX_COMMENT_CHARS = 4000


def dedupe_key(kind: str, payload: dict[str, Any]) -> str:
    canonical = json.dumps({"kind": kind, "payload": payload}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def _truncate(text: str, limit: int = MAX_COMMENT_CHARS) -> str:
    return text if len(text) <= limit else text[: limit - 20].rstrip() + "\n\n_(truncated)_"


def build_actions(
    *,
    repo: str,
    analysis: dict[str, Any],
    available_labels: list[str] | None,
    labels_error: str | None = None,
    include_category_label: bool = True,
    include_priority_label: bool = True,
    include_summary_comment: bool = True,
    include_info_request: bool = True,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Return (actions, decision trace). Pure function: no I/O, no DB."""
    classification = analysis.get("classification", {})
    priority = analysis.get("priority", {})
    completeness = analysis.get("missing_information", {})
    duplicates = analysis.get("duplicates", {})

    trace: dict[str, Any] = {"labels_checked": available_labels is not None, "labels_error": labels_error, "skipped": []}
    actions: list[dict[str, Any]] = []

    available = {name.lower(): name for name in (available_labels or [])}
    category = classification.get("category")
    candidate = classification.get("candidate_category")
    review_status = classification.get("review_status")

    def add_label(proposed: str | None, rationale: str, purpose: str) -> None:
        if not proposed:
            return
        if available_labels is None:
            trace["skipped"].append({"purpose": purpose, "label": proposed, "reason": "repository_labels_unavailable"})
            return
        canonical = available.get(proposed.lower())
        if canonical is None:
            trace["skipped"].append({"purpose": purpose, "label": proposed, "reason": "label_not_in_repository"})
            return
        actions.append({"kind": "add_label", "payload": {"label": canonical, "purpose": purpose}, "rationale": rationale})

    if include_category_label:
        if category and review_status == "auto_triaged":
            add_label(
                label_rules.resolve_category_label(repo, category),
                f"Model classified the issue as {category} with confidence {classification.get('confidence')} "
                f"(threshold {classification.get('threshold')}); review status {review_status}.",
                "category",
            )
        elif review_status == "needs_human_review" or not category:
            trace["skipped"].append(
                {
                    "purpose": "category_label",
                    "reason": "classification_needs_human_review",
                    "candidate": candidate,
                    "review_reasons": classification.get("review_reasons", []),
                }
            )

    if include_priority_label:
        level = priority.get("recommended_priority")
        if level in ("critical", "high"):
            add_label(
                label_rules.resolve_priority_label(repo, level),
                f"Priority recommendation '{level}' (score {priority.get('score')}/100) from the weighted heuristic "
                f"({priority.get('method')}). Not an ML prediction.",
                "priority",
            )
        elif level:
            trace["skipped"].append({"purpose": "priority_label", "reason": f"priority_{level}_not_labelled", "level": level})

    questions = completeness.get("clarification_questions", [])
    required_missing = [q for q in questions if q.get("severity") == "required"]
    if include_summary_comment:
        actions.append(
            {
                "kind": "post_comment",
                "payload": {"body": _truncate(render_summary_comment(analysis)), "purpose": "triage_summary"},
                "rationale": "Advisory triage summary: model prediction, confidence, priority recommendation and duplicate hints, clearly marked as unverified.",
            }
        )
    if include_info_request and required_missing:
        actions.append(
            {
                "kind": "post_comment",
                "payload": {"body": _truncate(render_info_request(analysis, required_missing)), "purpose": "request_more_info"},
                "rationale": f"{len(required_missing)} required field(s) are missing from the issue; ask the reporter for them.",
            }
        )
    elif include_info_request and not required_missing:
        trace["skipped"].append({"purpose": "request_more_info", "reason": "no_required_fields_missing", "duplicate_hint": (duplicates.get("candidates") or [None])[0]})

    return actions, trace


def render_summary_comment(analysis: dict[str, Any]) -> str:
    c = analysis.get("classification", {})
    p = analysis.get("priority", {})
    d = analysis.get("duplicates", {})
    lines = [
        "### HawkEye triage summary",
        "",
        "_Advisory: this comment was proposed by HawkEye-git and approved by a maintainer. "
        f"Model artifact `{analysis.get('model_version', 'unknown')}`._",
        "",
        "| Signal | Result |",
        "| --- | --- |",
        f"| Model top class | {c.get('candidate_category', 'unknown')} (confidence {c.get('confidence')}, threshold {c.get('threshold')}) |",
        f"| Assigned category | {c.get('category') or 'withheld - human review requested'} |",
        f"| Priority recommendation | {p.get('recommended_priority', 'unknown')} ({p.get('score')}/100, heuristic) |",
        f"| Completeness | {'required fields present' if analysis.get('missing_information', {}).get('complete') else 'required information missing'} |",
    ]
    candidates = d.get("candidates") or []
    if candidates:
        top = candidates[:3]
        refs = ", ".join(f"#{x['number']} (cosine {x['similarity']})" for x in top)
        lines.append(f"| Possibly related issues | {refs} - unverified |")
    reasons = c.get("review_reasons") or []
    if reasons:
        lines += ["", "Human review requested because: " + ", ".join(f"`{r}`" for r in reasons) + "."]
    lines += ["", "The priority score is a weighted keyword heuristic, not a trained model and not validated against priority labels."]
    return "\n".join(lines)


def render_info_request(analysis: dict[str, Any], questions: list[dict[str, Any]]) -> str:
    lines = [
        "### More information needed",
        "",
        "Thanks for the report. To triage this issue we still need:",
        "",
        *[f"- **{q['field'].replace('_', ' ')}**: {q['question']}" for q in questions],
        "",
        "_Generated from the repository's issue template checks by HawkEye-git; posted after maintainer approval._",
    ]
    llm_message = (analysis.get("llm") or {}).get("clarification_message")
    if llm_message:
        lines += ["", llm_message]
    return "\n".join(lines)


def create_proposal(
    session,
    *,
    issue: Issue,
    run: TriageRun,
    analysis: dict[str, Any],
    label_client=None,
    ttl_minutes: int | None = None,
    actor: str | None = None,
) -> ActionProposal:
    """Persist one PENDING proposal (or return the existing one for the same snapshot)."""
    existing = (
        session.query(ActionProposal)
        .filter(ActionProposal.issue_id == issue.id)
        .filter(ActionProposal.triage_run_id == run.id)
        .order_by(ActionProposal.id.desc())
        .first()
    )
    if existing is not None:
        return existing

    repo = issue.repository.full_name
    available: list[str] | None = None
    labels_error: str | None = None
    if label_client is not None:
        try:
            available = [str(x["name"]) for x in label_client.list_labels(repo) if isinstance(x, dict) and x.get("name")]
        except Exception as exc:  # noqa: BLE001 - no verified label list means no label actions
            labels_error = str(exc)[:200]

    actions, trace = build_actions(repo=repo, analysis=analysis, available_labels=available, labels_error=labels_error)
    settings = config.get_settings()
    ttl = ttl_minutes if ttl_minutes is not None else settings.proposal_ttl_minutes
    now = utcnow()
    proposal = ActionProposal(
        issue_id=issue.id,
        triage_run_id=run.id,
        state="PENDING",
        prediction={
            "model_version": run.model_version,
            "category": run.predicted_category,
            "candidate_category": run.candidate_category,
            "confidence": run.confidence,
            "threshold": run.threshold,
            "review_status": run.review_status,
            "review_reasons": run.review_reasons,
            "priority_score": run.priority_score,
            "priority_level": run.priority_level,
            "urgency_score": run.urgency_score,
            "duplicate_candidates": (analysis.get("duplicates") or {}).get("candidates", []),
            "completeness_complete": run.completeness_complete,
        },
        reviewed_snapshot={
            "content_fingerprint": issue.content_fingerprint,
            "github_updated_at": issue.github_updated_at,
            "title": issue.title,
            "state": issue.state,
            "labels": list(issue.labels or []),
        },
        expires_at=now + __import__("datetime").timedelta(minutes=ttl),
    )
    session.add(proposal)
    session.flush()
    for action in actions:
        if action["kind"] not in ALLOWED_KINDS:
            raise ValueError(f"action kind {action['kind']!r} is not in the allowlist")
        proposal.actions.append(
            ProposedAction(
                kind=action["kind"],
                payload=action["payload"],
                rationale=action["rationale"],
                approved=False,
                status="proposed",
                dedupe_key=dedupe_key(action["kind"], action["payload"]),
            )
        )
    audit.record(
        session,
        "proposal.created",
        f"Proposed {len(proposal.actions)} action(s) for {repo}#{issue.number}",
        actor=actor,
        repository=repo,
        issue_number=issue.number,
        proposal_id=proposal.id,
        detail={"prediction": proposal.prediction, "decision_trace": trace, "actions": actions},
    )
    session.commit()
    return proposal


def serialize_action(action: ProposedAction) -> dict[str, Any]:
    return {
        "id": action.id,
        "kind": action.kind,
        "payload": action.payload,
        "rationale": action.rationale,
        "approved": action.approved,
        "status": action.status,
        "execution": serialize_execution(action.execution) if action.execution else None,
    }


def serialize_execution(execution) -> dict[str, Any]:
    from ..persistence.time_utils import iso

    return {
        "id": execution.id,
        "status": execution.status,
        "attempt": execution.attempt,
        "response_status": execution.response_status,
        "response_body": execution.response_body,
        "error": execution.error,
        "github_object_url": execution.github_object_url,
        "executed_by": execution.executed_by,
        "created_at": iso(execution.created_at),
        "completed_at": iso(execution.completed_at),
    }


def serialize_proposal(proposal: ActionProposal) -> dict[str, Any]:
    from ..persistence.time_utils import iso

    issue = proposal.issue
    return {
        "id": proposal.id,
        "state": proposal.state,
        "issue": {
            "id": issue.id,
            "repository": issue.repository.full_name,
            "number": issue.number,
            "title": issue.title,
            "html_url": issue.html_url,
            "state": issue.state,
            "labels": list(issue.labels or []),
            "author_login": issue.author_login,
            "content_fingerprint": issue.content_fingerprint,
            "github_updated_at": issue.github_updated_at,
        },
        "prediction": proposal.prediction,
        "reviewed_snapshot": proposal.reviewed_snapshot,
        "actions": [serialize_action(a) for a in proposal.actions],
        "expires_at": iso(proposal.expires_at),
        "decided_by": proposal.decided_by,
        "decided_at": iso(proposal.decided_at),
        "decision_note": proposal.decision_note,
        "created_at": iso(proposal.created_at),
        "updated_at": iso(proposal.updated_at),
        "execution_started_at": iso(proposal.execution_started_at),
        "execution_finished_at": iso(proposal.execution_finished_at),
    }


def approve(session, proposal: ActionProposal, *, maintainer: str, action_ids: list[int], note: str | None = None) -> ActionProposal:
    """Mark exactly the selected actions as approved. Unknown ids are rejected."""
    from .approvals import transition

    if proposal.state != "PENDING":
        from .approvals import TransitionError

        raise TransitionError(409, f"Only a PENDING proposal can be approved (this one is {proposal.state})", "invalid_transition")
    ids = set(action_ids)
    known = {a.id for a in proposal.actions}
    unknown = ids - known
    if unknown:
        raise ValueError(f"action ids {sorted(unknown)} do not belong to proposal {proposal.id}")
    if not ids:
        raise ValueError("select at least one action to approve")
    for action in proposal.actions:
        action.approved = action.id in ids
    return transition(session, proposal, "APPROVED", actor=maintainer, actor_type="maintainer", note=note, detail={"approved_action_ids": sorted(ids)})


def edit_action(session, proposal: ActionProposal, *, action_id: int, payload: dict[str, Any], rationale: str | None, maintainer: str) -> ProposedAction:
    """Maintainers may rewrite a proposed comment or remove/replace a label before approval."""
    if proposal.state != "PENDING":
        raise ValueError(f"only PENDING proposals can be edited (this one is {proposal.state})")
    action = next((a for a in proposal.actions if a.id == action_id), None)
    if action is None:
        raise ValueError(f"action {action_id} does not belong to proposal {proposal.id}")
    new_payload = dict(action.payload)
    if action.kind == "add_label":
        label = str(payload.get("label", "")).strip()
        if not label or len(label) > label_rules.MAX_LABEL_LENGTH:
            raise ValueError("label must be 1..50 characters")
        new_payload["label"] = label
    elif action.kind == "post_comment":
        body = str(payload.get("body", "")).strip()
        if not body or len(body) > MAX_COMMENT_CHARS:
            raise ValueError(f"comment body must be 1..{MAX_COMMENT_CHARS} characters")
        new_payload["body"] = body
    else:
        raise ValueError(f"action kind {action.kind!r} cannot be edited")
    before = dict(action.payload)
    action.payload = new_payload
    action.dedupe_key = dedupe_key(action.kind, new_payload)
    if rationale is not None:
        action.rationale = rationale[:500]
    audit.record(
        session,
        "proposal.action_edited",
        f"Maintainer {maintainer} edited action {action.id} on proposal {proposal.id}",
        actor=maintainer,
        actor_type="maintainer",
        repository=proposal.issue.repository.full_name,
        issue_number=proposal.issue.number,
        proposal_id=proposal.id,
        detail={"action_id": action.id, "before": before, "after": new_payload},
    )
    session.commit()
    return action


def remove_action(session, proposal: ActionProposal, *, action_id: int, maintainer: str) -> None:
    if proposal.state != "PENDING":
        raise ValueError(f"only PENDING proposals can be edited (this one is {proposal.state})")
    action = next((a for a in proposal.actions if a.id == action_id), None)
    if action is None:
        raise ValueError(f"action {action_id} does not belong to proposal {proposal.id}")
    if len(proposal.actions) == 1:
        raise ValueError("a proposal must keep at least one action; reject it instead")
    audit.record(
        session,
        "proposal.action_removed",
        f"Maintainer {maintainer} removed action {action.id} from proposal {proposal.id}",
        actor=maintainer,
        actor_type="maintainer",
        repository=proposal.issue.repository.full_name,
        issue_number=proposal.issue.number,
        proposal_id=proposal.id,
        detail={"action_id": action.id, "kind": action.kind, "payload": action.payload},
    )
    proposal.actions.remove(action)
    session.commit()
