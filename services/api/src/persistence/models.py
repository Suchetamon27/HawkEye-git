"""ORM models for the approval workflow.

Design notes
------------
* `issues` is unique on `(repository_id, number)` - the same issue number in two
  repositories is two issues.
* `webhook_deliveries.delivery_id` is unique, so a redelivered webhook is
  processed exactly once.
* `triage_runs` keeps the model version and the full analysis payload; a
  proposal copies the prediction it was built from (`action_proposals.prediction`)
  so later model changes never rewrite history.
* `action_executions.idempotency_key` is unique: one record per (proposal,
  action, snapshot). Retries reuse the row instead of repeating a GitHub write.
* Times are stored as UTC; SQLite returns naive datetimes, so use the helpers in
  `time_utils` rather than comparing against `datetime.now()` directly.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)


class Repository(Base, TimestampMixin):
    __tablename__ = "repositories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # GitHub names are case-insensitive; always stored lowercased (`owner/name`).
    full_name: Mapped[str] = mapped_column(String(200), unique=True, index=True, nullable=False)
    github_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    installation_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    issues: Mapped[list["Issue"]] = relationship(back_populates="repository", cascade="all, delete-orphan")


class WebhookDelivery(Base):
    __tablename__ = "webhook_deliveries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # X-GitHub-Delivery: unique, so a redelivery is detected before any work is done.
    delivery_id: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    event: Mapped[str] = mapped_column(String(64), nullable=False)
    action: Mapped[str | None] = mapped_column(String(64), nullable=True)
    installation_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    repository_full_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    sender_login: Mapped[str | None] = mapped_column(String(120), nullable=True)
    issue_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    payload_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    payload_size: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    signature_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="received", index=True)
    # received | processed | ignored | duplicate | rejected | failed
    outcome_detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    signature_header: Mapped[str | None] = mapped_column(String(120), nullable=True)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (Index("ix_webhook_deliveries_event_status", "event", "status"),)


class Issue(Base, TimestampMixin):
    __tablename__ = "issues"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    repository_id: Mapped[int] = mapped_column(ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False)
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    github_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False, default="")
    author_login: Mapped[str | None] = mapped_column(String(120), nullable=True)
    state: Mapped[str] = mapped_column(String(32), nullable=False, default="open")
    html_url: Mapped[str] = mapped_column(String(400), nullable=False)
    labels: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    # Snapshot guard: an approval is only executed while both are unchanged.
    content_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    github_updated_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_event: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_event_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    repository: Mapped[Repository] = relationship(back_populates="issues")
    triage_runs: Mapped[list["TriageRun"]] = relationship(back_populates="issue", cascade="all, delete-orphan")

    __table_args__ = (UniqueConstraint("repository_id", "number", name="uq_issues_repository_number"),)


class TriageRun(Base):
    __tablename__ = "triage_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    issue_id: Mapped[int] = mapped_column(ForeignKey("issues.id", ondelete="CASCADE"), nullable=False)
    delivery_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # Every run records the artifact that produced it.
    model_version: Mapped[str] = mapped_column(String(64), nullable=False)
    content_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    predicted_category: Mapped[str | None] = mapped_column(String(64), nullable=True)
    candidate_category: Mapped[str] = mapped_column(String(64), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    threshold: Mapped[float] = mapped_column(Float, nullable=False)
    review_status: Mapped[str] = mapped_column(String(32), nullable=False)
    review_reasons: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    warnings: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    priority_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    priority_level: Mapped[str | None] = mapped_column(String(32), nullable=True)
    urgency_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    duplicate_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completeness_complete: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    analysis: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    issue: Mapped[Issue] = relationship(back_populates="triage_runs")
    proposals: Mapped[list["ActionProposal"]] = relationship(back_populates="triage_run")

    __table_args__ = (Index("ix_triage_runs_issue_created", "issue_id", "created_at"),)


class ActionProposal(Base):
    __tablename__ = "action_proposals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    issue_id: Mapped[int] = mapped_column(ForeignKey("issues.id", ondelete="CASCADE"), nullable=False, index=True)
    triage_run_id: Mapped[int] = mapped_column(ForeignKey("triage_runs.id", ondelete="CASCADE"), nullable=False, index=True)
    state: Mapped[str] = mapped_column(String(32), nullable=False, default="PENDING", index=True)
    # The prediction this proposal was generated from, frozen at creation time.
    prediction: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    reviewed_snapshot: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    decided_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decision_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    execution_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    execution_finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    issue: Mapped[Issue] = relationship()
    triage_run: Mapped[TriageRun] = relationship(back_populates="proposals")
    actions: Mapped[list["ProposedAction"]] = relationship(
        back_populates="proposal", cascade="all, delete-orphan", order_by="ProposedAction.id"
    )

    __table_args__ = (Index("ix_action_proposals_state_expires", "state", "expires_at"),)


class ProposedAction(Base):
    __tablename__ = "proposed_actions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    proposal_id: Mapped[int] = mapped_column(ForeignKey("action_proposals.id", ondelete="CASCADE"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    # add_label | post_comment
    payload: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    rationale: Mapped[str] = mapped_column(Text, nullable=False, default="")
    approved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="proposed")
    # sha256(kind + canonical payload); a JSON column cannot be uniquely indexed
    # portably, and one proposal must never contain the same action twice.
    dedupe_key: Mapped[str] = mapped_column(String(64), nullable=False)
    execution: Mapped["ActionExecution | None"] = relationship(back_populates="action", uselist=False, cascade="all, delete-orphan")
    proposal: Mapped[ActionProposal] = relationship(back_populates="actions")

    __table_args__ = (UniqueConstraint("proposal_id", "dedupe_key", name="uq_proposed_actions_dedupe"),)


class ActionExecution(Base):
    __tablename__ = "action_executions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    proposal_id: Mapped[int] = mapped_column(ForeignKey("action_proposals.id", ondelete="CASCADE"), nullable=False, index=True)
    action_id: Mapped[int] = mapped_column(ForeignKey("proposed_actions.id", ondelete="CASCADE"), nullable=False)
    executed_by: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending", index=True)
    # executed | failed | skipped_already_applied
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    request_summary: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    response_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    response_body: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    github_object_url: Mapped[str | None] = mapped_column(String(400), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    action: Mapped[ProposedAction] = relationship(back_populates="execution")


class MaintainerFeedback(Base):
    """Optional later-phase signal: what the maintainer actually decided, per issue."""

    __tablename__ = "maintainer_feedback"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    issue_id: Mapped[int] = mapped_column(ForeignKey("issues.id", ondelete="CASCADE"), nullable=False, index=True)
    proposal_id: Mapped[int | None] = mapped_column(ForeignKey("action_proposals.id", ondelete="SET NULL"), nullable=True)
    maintainer: Mapped[str] = mapped_column(String(120), nullable=False)
    field: Mapped[str] = mapped_column(String(64), nullable=False)
    # e.g. duplicate_confirmation, category_correction, priority_override
    predicted: Mapped[str | None] = mapped_column(String(64), nullable=True)
    corrected: Mapped[str | None] = mapped_column(String(64), nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class AuditEvent(Base):
    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    actor: Mapped[str | None] = mapped_column(String(120), nullable=True)
    actor_type: Mapped[str] = mapped_column(String(32), nullable=False, default="system")
    # system | maintainer | github
    repository: Mapped[str | None] = mapped_column(String(200), nullable=True, index=True)
    issue_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    proposal_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    delivery_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    detail: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    # Keep secrets out of the audit trail: detail is redacted before insert.
    request_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(300), nullable=True)

    __table_args__ = (Index("ix_audit_events_repo_issue", "repository", "issue_number"),)
