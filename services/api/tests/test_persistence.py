"""Persistence invariants, migrations and the read models behind the UI."""

from __future__ import annotations

import subprocess
import sys
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy.exc import IntegrityError

from src.automation import approvals
from src.persistence import database, models
from src.persistence.models import (
    ActionProposal,
    AuditEvent,
    Issue,
    Repository,
    TriageRun,
    WebhookDelivery,
)
from src.persistence.time_utils import as_utc, utcnow

from .automation_conftest import issue_payload, post_webhook
from .test_auth import login

API_DIR = Path(__file__).resolve().parents[1]


def test_issue_is_unique_per_repository_and_number(automation_env, db):
    repo = Repository(full_name="frappe/erpnext")
    db.add(repo)
    db.flush()
    for _ in range(1):
        db.add(Issue(repository_id=repo.id, number=7, title="t", body="b", html_url="u", content_fingerprint="f", labels=[]))
    db.commit()
    db.add(Issue(repository_id=repo.id, number=7, title="t2", body="b", html_url="u", content_fingerprint="f", labels=[]))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_webhook_delivery_id_is_unique(automation_env, db):
    kwargs = dict(event="issues", payload_sha256="x", payload_size=1, signature_verified=True, status="processed")
    db.add(WebhookDelivery(delivery_id="dup", **kwargs))
    db.commit()
    db.add(WebhookDelivery(delivery_id="dup", **kwargs))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_every_triage_run_and_proposal_keeps_its_model_version_and_prediction(automation_client, automation_env, db):
    post_webhook(automation_client, issue_payload(number=1), delivery="d-p1")
    post_webhook(automation_client, issue_payload(number=1, title="Renamed title", action="edited"), delivery="d-p2")
    runs = db.query(TriageRun).order_by(TriageRun.id).all()
    assert len(runs) == 2 and {r.model_version for r in runs} == {"triage-v1"}
    proposals = db.query(ActionProposal).order_by(ActionProposal.id).all()
    assert len(proposals) == 2
    assert all(p.prediction["model_version"] == "triage-v1" for p in proposals)
    assert all(p.state == "PENDING" for p in proposals)
    # The earlier proposal keeps the prediction it was generated from.
    assert proposals[0].prediction["confidence"] == pytest.approx(runs[0].confidence)


def test_rejected_proposal_rows_cannot_be_flipped_back_by_a_direct_write(automation_env, db):
    """Belt and braces: the executor checks state, so a stray boolean cannot enable it."""
    from src.automation import executor

    repo = Repository(full_name="frappe/erpnext", installation_id=1)
    db.add(repo)
    db.flush()
    issue = Issue(repository_id=repo.id, number=5, title="t", body="b", html_url="u", content_fingerprint=executor.content_fingerprint("t", "b"), labels=[])
    db.add(issue)
    db.flush()
    run = TriageRun(issue_id=issue.id, model_version="triage-v1", content_fingerprint=issue.content_fingerprint, candidate_category="Bug", confidence=0.9, threshold=0.6, review_status="auto_triaged", analysis={})
    db.add(run)
    db.flush()
    proposal = ActionProposal(issue_id=issue.id, triage_run_id=run.id, state="REJECTED", prediction={}, reviewed_snapshot={}, expires_at=utcnow() + timedelta(hours=1))
    db.add(proposal)
    db.commit()
    with pytest.raises(executor.ExecutionBlocked) as blocked:
        executor.execute_proposal(db, proposal, maintainer="maintainer")
    assert blocked.value.code == "rejected"


def test_dashboard_summary_counts_come_from_the_database(automation_client, automation_env, db):
    login(automation_client)
    empty = automation_client.get("/dashboard/summary").json()
    assert empty["totals"]["issues"] == 0 and empty["totals"]["pending_approvals"] == 0
    assert sum(empty["category_distribution"].values()) == 0

    post_webhook(automation_client, issue_payload(number=1), delivery="d-s1")
    post_webhook(automation_client, issue_payload(number=2, title="How do I print an invoice?", body="Hello, how can I print a sales invoice for my company? Thanks"), delivery="d-s2")
    summary = automation_client.get("/dashboard/summary").json()
    totals = summary["totals"]
    assert totals["issues"] == 2 and totals["issues_analysed"] == 2 and totals["triage_runs"] == 2
    assert totals["pending_approvals"] == 2 and totals["proposals"] == 2
    assert sum(summary["category_distribution"].values()) == 2
    assert summary["category_distribution"]["withheld"] == 1  # the question is routed to review
    assert sum(summary["priority_distribution"].values()) == 2
    assert summary["model_versions"] == {"triage-v1": 2}
    assert summary["recent_activity"] and summary["recent_activity"][0]["event_type"] == "proposal.created"


def test_queue_filters_by_category_priority_review_duplicates_and_approval(automation_client, automation_env):
    login(automation_client)
    post_webhook(automation_client, issue_payload(number=1), delivery="d-q1")
    post_webhook(
        automation_client,
        issue_payload(number=2, title="How do I print an invoice?", body="Hello, how can I print a sales invoice for my company? Thanks"),
        delivery="d-q2",
    )
    everything = automation_client.get("/queue").json()
    assert everything["total"] == 2
    # Highest priority first.
    assert everything["items"][0]["issue"]["number"] == 1

    bug = automation_client.get("/queue", params={"category": "Bug"}).json()
    assert [i["issue"]["number"] for i in bug["items"]] == [1]
    withheld = automation_client.get("/queue", params={"category": "withheld"}).json()
    assert [i["issue"]["number"] for i in withheld["items"]] == [2]
    review = automation_client.get("/queue", params={"review": "true"}).json()
    assert [i["issue"]["number"] for i in review["items"]] == [2]
    pending = automation_client.get("/queue", params={"approval": "PENDING"}).json()
    assert pending["total"] == 2
    none_yet = automation_client.get("/queue", params={"approval": "APPROVED"}).json()
    assert none_yet["total"] == 0
    searched = automation_client.get("/queue", params={"search": "#2"}).json()
    assert searched["total"] == 1 and searched["items"][0]["issue"]["number"] == 2
    by_priority = automation_client.get("/queue", params={"priority": everything["items"][0]["triage"]["priority_level"]}).json()
    assert by_priority["total"] >= 1


def test_queue_exposes_priority_explanation_questions_and_approval_state(automation_client, automation_env):
    login(automation_client)
    post_webhook(automation_client, issue_payload(number=3), delivery="d-q3")
    item = automation_client.get("/queue").json()["items"][0]
    triage = item["triage"]
    assert triage["priority_explanation"] and triage["model_version"] == "triage-v1"
    assert isinstance(triage["clarification_questions"], list)
    assert item["approval"]["proposal_id"] and item["approval"]["state"] == "PENDING"
    assert item["approval"]["action_count"] >= 1
    # The full analysis contains the same classification the /triage endpoint returns.
    assert triage["analysis"]["classification"]["candidate_category"] == triage["candidate_category"]


def test_activity_feed_records_the_whole_pipeline_in_order(automation_client, automation_env):
    login(automation_client)
    post_webhook(automation_client, issue_payload(number=4), delivery="d-a1")
    feed = automation_client.get("/activity", params={"limit": 100}).json()
    types = [e["event_type"] for e in feed["items"]]
    for expected in ("issue.received", "triage.completed", "proposal.created"):
        assert expected in types
    assert types.index("proposal.created") < types.index("triage.completed") < types.index("issue.received")  # newest first
    assert feed["event_types"]["triage.completed"] == 1
    filtered = automation_client.get("/activity", params={"event_type": "proposal.created"}).json()
    assert filtered["total"] == 1 and filtered["items"][0]["event_type"] == "proposal.created"
    assert "detail" in filtered["items"][0]


def test_audit_detail_redacts_secret_like_keys(automation_env, db):
    from src.automation import audit

    audit.record(db, "test.event", "summary", detail={"token": "abc", "nested": {"api_key": "k", "ok": "visible"}, "authorization": "Bearer x", "list": [{"signature": "s"}]})
    db.commit()
    row = db.query(AuditEvent).filter(AuditEvent.event_type == "test.event").one()
    assert row.detail["token"] == "[redacted]" and row.detail["nested"]["api_key"] == "[redacted]"
    assert row.detail["nested"]["ok"] == "visible" and row.detail["authorization"] == "[redacted]"
    assert row.detail["list"][0]["signature"] == "[redacted]"


def test_webhook_deliveries_endpoint_lists_processed_and_rejected(automation_client, automation_env):
    login(automation_client)
    post_webhook(automation_client, issue_payload(), delivery="d-list-1")
    post_webhook(automation_client, issue_payload(), delivery="d-list-2", signature="sha256=deadbeef")
    items = automation_client.get("/webhooks/deliveries").json()["items"]
    by_id = {i["delivery_id"]: i for i in items}
    assert by_id["d-list-1"]["status"] == "processed" and by_id["d-list-1"]["signature_verified"] is True
    assert by_id["d-list-2"]["status"] == "rejected" and by_id["d-list-2"]["signature_verified"] is False


def test_expiry_sweep_marks_only_due_proposals(automation_client, automation_env, db):
    post_webhook(automation_client, issue_payload(number=6), delivery="d-e1")
    post_webhook(automation_client, issue_payload(number=7), delivery="d-e2")
    proposals = db.query(ActionProposal).order_by(ActionProposal.id).all()
    proposals[0].expires_at = utcnow() - timedelta(minutes=5)
    db.commit()
    assert approvals.expire_due(db) == 1
    db.refresh(proposals[0])
    db.refresh(proposals[1])
    assert proposals[0].state == "EXPIRED" and proposals[1].state == "PENDING"


def test_naive_sqlite_timestamps_compare_correctly(automation_env):
    naive = utcnow().replace(tzinfo=None)
    assert as_utc(naive).tzinfo is not None
    assert as_utc(naive) <= utcnow() + timedelta(seconds=1)


def test_alembic_migration_builds_the_same_schema_as_the_models(tmp_path):
    """`alembic upgrade head` on a fresh database must match Base.metadata."""
    db_path = tmp_path / "migrated.db"
    env = {"DATABASE_URL": f"sqlite:///{db_path}", "PATH": "/usr/local/bin:/usr/bin:/bin"}
    result = subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=API_DIR, env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    from sqlalchemy import create_engine, inspect

    engine = create_engine(f"sqlite:///{db_path}")
    migrated = set(inspect(engine).get_table_names())
    assert migrated - {"alembic_version"} == set(models.Base.metadata.tables)
    for table in models.Base.metadata.tables.values():
        migrated_columns = {c["name"] for c in inspect(engine).get_columns(table.name)}
        assert migrated_columns == {c.name for c in table.columns}, table.name
    engine.dispose()


def test_alembic_downgrade_removes_every_table(tmp_path):
    db_path = tmp_path / "downgraded.db"
    env = {"DATABASE_URL": f"sqlite:///{db_path}", "PATH": "/usr/local/bin:/usr/bin:/bin"}
    assert subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=API_DIR, env=env, capture_output=True).returncode == 0
    assert subprocess.run([sys.executable, "-m", "alembic", "downgrade", "base"], cwd=API_DIR, env=env, capture_output=True).returncode == 0
    from sqlalchemy import create_engine, inspect

    engine = create_engine(f"sqlite:///{db_path}")
    assert set(inspect(engine).get_table_names()) <= {"alembic_version"}
    engine.dispose()


def test_configured_database_url_accepts_postgres_and_sqlite(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgres://user:pw@host:5432/db")
    url = database.configured_url()
    assert database.is_postgres(url)
    assert database._normalise(url).startswith("postgresql://")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert database.configured_url().startswith("sqlite:///")
