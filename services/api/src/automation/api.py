"""FastAPI routes for the automation, approval and audit layer.

Mounted by `src.main` next to the existing read-only routes. Protected routes
require a maintainer session cookie; every mutation additionally requires the
session CSRF token and an allowed Origin (see docs/SECURITY_MODEL.md).
"""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone
from typing import Annotated, Any, Iterator

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..persistence import database
from ..persistence.models import ActionProposal, Repository, WebhookDelivery
from ..persistence.time_utils import iso
from . import approvals as approval_rules
from . import audit, auth, config, dashboard, executor, proposals, ratelimit, webhook
from .github_app import GitHubAppClient, GitHubAppError
from .processor import ProcessingError, process_issue_event

LOGGER = logging.getLogger(__name__)
router = APIRouter()

_db_ready = False


def ensure_database() -> None:
    """Create missing tables once per process. Alembic owns real migrations."""
    global _db_ready
    if not _db_ready:
        database.init_database()
        _db_ready = True


def reset_database_state() -> None:
    """Test hook: forget the cached engine and the init flag."""
    global _db_ready
    _db_ready = False
    database.reset_for_tests()


def db_session() -> Iterator[Session]:
    ensure_database()
    with database.session_scope() as session:
        yield session


DbSession = Annotated[Session, Depends(db_session)]


# ---- error helpers ---------------------------------------------------------------


def _http(exc: auth.AuthError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail=exc.message, headers={"X-Error-Code": exc.code})


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()[:64]
    return (request.client.host if request.client else "unknown")[:64]


def _user_agent(request: Request) -> str:
    return (request.headers.get("user-agent") or "")[:300]


def _rate_limit(key: str, limit: int, window_s: int, request: Request) -> None:
    result = ratelimit.limiter.check(key, limit, window_s)
    if not result.allowed:
        raise HTTPException(
            status_code=429,
            detail="Too many requests; slow down and retry shortly.",
            headers={"Retry-After": str(result.retry_after)},
        )


# ---- dependencies ------------------------------------------------------------------


def _session_token(request: Request) -> str | None:
    """Cookie first, then an `Authorization: Bearer` fallback.

    The bearer fallback exists because third-party cookies are blocked by default
    in some browsers (Safari ITP), which would make a Vercel-to-Render deployment
    impossible to sign in to. It carries the same signed session value; the
    frontend keeps it in sessionStorage only. See docs/SECURITY_MODEL.md.
    """
    cookie = request.cookies.get(auth.COOKIE_NAME)
    if cookie:
        return cookie
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip() or None
    return None


def current_session(request: Request) -> auth.Session:
    try:
        return auth.require_maintainer(_session_token(request))
    except auth.AuthError as exc:
        raise _http(exc) from None


def guarded_session(request: Request, session: Annotated[auth.Session, Depends(current_session)]) -> auth.Session:
    """Maintainer session + CSRF token + Origin check, for every state-changing call."""
    try:
        auth.check_origin(request.headers.get("origin"), request.headers.get("referer"))
        auth.check_csrf(session, request.headers.get(auth.CSRF_HEADER))
    except auth.AuthError as exc:
        raise _http(exc) from None
    settings = config.get_settings()
    _rate_limit(f"approval:{session.login}", settings.rate_limit_approval, settings.rate_limit_window_s, request)
    return session


CurrentSession = Annotated[auth.Session, Depends(current_session)]
Guarded = Annotated[auth.Session, Depends(guarded_session)]


# ---- auth --------------------------------------------------------------------------


class LoginRequest(BaseModel):
    login: str | None = Field(default=None, max_length=120, description="Only used by the local dev login (AUTH_DEV_LOGIN=1).")


def _set_session_cookie(response: Response, session: auth.Session) -> None:
    settings = config.get_settings()
    response.set_cookie(
        key=auth.COOKIE_NAME,
        value=auth.encode_session(session),
        max_age=settings.session_ttl_minutes * 60,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        path="/",
    )


def _me_payload(session: auth.Session) -> dict[str, Any]:
    settings = config.get_settings()
    rule = settings.allowed_maintainers.get(session.login)
    repos: list[str] | str = "*" if rule is None or "*" in rule.repositories else sorted(rule.repositories)
    return {
        "authenticated": True,
        "login": session.login,
        "name": session.name,
        "avatar_url": session.avatar_url,
        "via": session.via,
        "csrf_token": session.csrf,
        "session_token": auth.encode_session(session),
        "expires_at": iso(datetime.fromtimestamp(session.expires_at, tz=timezone.utc)),
        "allowed_repositories": repos,
        "capabilities": settings.capabilities(),
    }


@router.get("/auth/me")
def auth_me(request: Request) -> dict[str, Any]:
    """Always 200: `authenticated: false` when there is no valid session."""
    settings = config.get_settings()
    try:
        session = auth.require_maintainer(_session_token(request))
    except auth.AuthError as exc:
        return {"authenticated": False, "reason": exc.code, "capabilities": settings.capabilities(), "oauth_configured": settings.oauth_configured, "dev_login_enabled": auth.dev_login_allowed()}
    return _me_payload(session)


@router.post("/auth/login")
def auth_login(payload: LoginRequest | None, request: Request, response: Response) -> dict[str, Any]:
    """Local dev login (`AUTH_DEV_LOGIN=1`). With GitHub OAuth configured, the UI
    uses `/auth/github/authorize` instead; this endpoint says so rather than
    inventing a session."""
    settings = config.get_settings()
    _rate_limit(f"login:{_client_ip(request)}", settings.rate_limit_login, settings.rate_limit_window_s, request)
    if not auth.dev_login_allowed():
        detail = (
            "GitHub OAuth is required on this server: start at GET /auth/github/authorize."
            if settings.oauth_configured
            else "No login method is configured (set GitHub OAuth credentials, or AUTH_DEV_LOGIN=1 for local development)."
        )
        raise HTTPException(status_code=400, detail=detail, headers={"X-Error-Code": "dev_login_disabled"})
    try:
        auth.check_origin(request.headers.get("origin"), request.headers.get("referer"))
        session = auth.dev_login((payload.login if payload else "") or "")
    except auth.AuthError as exc:
        raise _http(exc) from None
    _set_session_cookie(response, session)
    return _me_payload(session)


@router.get("/auth/github/authorize")
def auth_github_authorize() -> dict[str, Any]:
    settings = config.get_settings()
    state = auth.new_csrf()
    redirect_uri = f"{str(_api_base())}/auth/github/callback"
    try:
        url = auth.build_login_url(state=state, redirect_uri=redirect_uri)
    except auth.AuthError as exc:
        raise _http(exc) from None
    response = JSONResponse({"authorize_url": url, "state": state, "redirect_uri": redirect_uri})
    response.set_cookie("hawkeye_oauth_state", state, max_age=600, httponly=True, secure=settings.cookie_secure, samesite=settings.cookie_samesite, path="/")
    return response


def _api_base() -> str:
    import os

    return (os.environ.get("API_BASE_URL", "").strip() or "http://localhost:8000").rstrip("/")


@router.get("/auth/github/callback")
def auth_github_callback(request: Request, code: str = Query(min_length=1, max_length=200), state: str = Query(min_length=1, max_length=200)) -> Response:
    settings = config.get_settings()
    expected = request.cookies.get("hawkeye_oauth_state")
    if not expected or expected != state:
        raise HTTPException(status_code=400, detail="OAuth state does not match this browser session.", headers={"X-Error-Code": "oauth_state_mismatch"})
    redirect_uri = f"{_api_base()}/auth/github/callback"
    try:
        identity = auth.exchange_code_for_identity(code, redirect_uri=redirect_uri)
    except auth.AuthError as exc:
        raise _http(exc) from None
    if not settings.allows_login(identity["login"]):
        raise HTTPException(status_code=403, detail=f"{identity['login']} is not in ALLOWED_MAINTAINERS.", headers={"X-Error-Code": "not_a_maintainer"})
    session = auth.create_session(
        login=identity["login"],
        name=identity.get("name"),
        avatar_url=identity.get("avatar_url"),
        github_id=identity.get("github_id"),
        via="oauth",
    )
    target = settings.frontend_origin or (settings.cors_origins[0] if settings.cors_origins else "/")
    response = RedirectResponse(url=f"{target}/?auth=ok", status_code=302)
    _set_session_cookie(response, session)
    response.delete_cookie("hawkeye_oauth_state", path="/")
    return response


@router.post("/auth/logout")
def auth_logout(request: Request, response: Response) -> dict[str, Any]:
    settings = config.get_settings()
    try:
        session = auth.require_maintainer(_session_token(request))
        auth.check_origin(request.headers.get("origin"), request.headers.get("referer"))
        auth.check_csrf(session, request.headers.get(auth.CSRF_HEADER))
    except auth.AuthError as exc:
        raise _http(exc) from None
    response.delete_cookie(auth.COOKIE_NAME, path="/")
    ensure_database()
    with database.session_scope() as db:
        audit.record(db, "auth.logout", f"{session.login} signed out", actor=session.login, actor_type="maintainer", request_ip=_client_ip(request), user_agent=_user_agent(request))
    return {"authenticated": False}


# ---- webhook -----------------------------------------------------------------------


@router.post("/webhooks/github")
async def github_webhook(request: Request) -> JSONResponse:
    settings = config.get_settings()
    _rate_limit(f"webhook:{_client_ip(request)}", settings.rate_limit_webhook, settings.rate_limit_window_s, request)
    body = await request.body()
    try:
        payload = json.loads(body.decode("utf-8")) if body else None
    except (json.JSONDecodeError, UnicodeDecodeError):
        payload = None
    headers = {k: v for k, v in request.headers.items()}

    def _handle() -> tuple[int, dict[str, Any]]:
        ensure_database()
        with database.session_scope() as session:
            outcome = webhook.handle_delivery(session, body=body, headers=headers, payload=payload if isinstance(payload, dict) else None, request_ip=_client_ip(request))
            if outcome.status != "accepted" or outcome.delivery is None:
                return outcome.http_status, {"status": outcome.status, "detail": outcome.detail, "delivery_id": outcome.delivery_id}
            try:
                result = process_issue_event(
                    session,
                    outcome.delivery,
                    outcome.payload or {},
                    triage_runner=_triage_runner(),
                    label_client_factory=_label_client_factory(session),
                )
            except ProcessingError as exc:
                return 503, {"status": "failed", "detail": exc.message, "delivery_id": outcome.delivery_id}
            except Exception as exc:  # noqa: BLE001 - never leave GitHub without a response
                LOGGER.exception("webhook processing failed")
                return 500, {"status": "failed", "detail": str(exc)[:200], "delivery_id": outcome.delivery_id}
            status_value = result.get("status", "processed")
            return 200, {"delivery_id": outcome.delivery_id, **result, "status": status_value}

    status_code, content = await asyncio.to_thread(_handle)
    return JSONResponse(status_code=status_code, content=content)


def _triage_runner():
    """The existing triage path, imported lazily to avoid a circular import."""
    from .. import main

    def run(*, title: str, body: str, repo: str, issue_number: int | None) -> dict[str, Any]:
        model = main.model_dep()
        index = main.get_duplicate_index()
        req = main.TriageRequest(title=title[:512] or "(untitled)", body=body[:65_536], repo=repo, issue_number=issue_number)
        return main.run_triage(req, model, index).model_dump()

    return run


def _label_client_factory(session: Session):
    settings = config.get_settings()

    def factory(installation_id: int) -> GitHubAppClient | None:
        if not settings.github_app_configured:
            return None
        return GitHubAppClient(installation_id, session)

    return factory if settings.github_app_configured else None


# ---- dashboard / queue / activity --------------------------------------------------


@router.get("/dashboard/summary")
def dashboard_summary(session: CurrentSession, db: DbSession) -> dict[str, Any]:
    payload = dashboard.summary(db)
    payload["viewer"] = session.login
    return payload


@router.get("/queue")
def triage_queue(
    session: CurrentSession,
    db: DbSession,
    search: str | None = Query(default=None, max_length=120),
    category: str | None = Query(default=None, max_length=40),
    priority: str | None = Query(default=None, max_length=20),
    review: bool | None = Query(default=None),
    duplicates: bool | None = Query(default=None),
    approval: str | None = Query(default=None, max_length=32),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    payload = dashboard.queue(
        db,
        search=search,
        category=category,
        priority=priority,
        review=review,
        duplicates=duplicates,
        approval=approval,
        limit=limit,
        offset=offset,
    )
    payload["viewer"] = session.login
    return payload


@router.get("/activity")
def activity_feed(
    session: CurrentSession,
    db: DbSession,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    event_type: str | None = Query(default=None, max_length=64),
) -> dict[str, Any]:
    return dashboard.activity(db, limit=limit, offset=offset, event_type=event_type)


@router.get("/webhooks/deliveries")
def webhook_deliveries(session: CurrentSession, db: DbSession, limit: int = Query(default=25, ge=1, le=100)) -> dict[str, Any]:
    rows = db.query(WebhookDelivery).order_by(WebhookDelivery.id.desc()).limit(limit).all()
    return {
        "items": [
            {
                "id": r.id,
                "delivery_id": r.delivery_id,
                "event": r.event,
                "action": r.action,
                "repository": r.repository_full_name,
                "issue_number": r.issue_number,
                "status": r.status,
                "outcome_detail": r.outcome_detail,
                "signature_verified": r.signature_verified,
                "received_at": iso(r.received_at),
                "processed_at": iso(r.processed_at),
                "sender_login": r.sender_login,
            }
            for r in rows
        ]
    }


@router.get("/repositories")
def repositories(session: CurrentSession, db: DbSession) -> dict[str, Any]:
    rows = db.query(Repository).order_by(Repository.full_name).all()
    return {
        "items": [
            {
                "id": r.id,
                "full_name": r.full_name,
                "installation_id": r.installation_id,
                "is_active": r.is_active,
                "last_synced_at": iso(r.last_synced_at),
            }
            for r in rows
        ]
    }


# ---- approvals ---------------------------------------------------------------------


def _proposal_or_404(db: Session, proposal_id: int) -> ActionProposal:
    proposal = db.query(ActionProposal).filter(ActionProposal.id == proposal_id).first()
    if proposal is None:
        raise HTTPException(status_code=404, detail=f"Proposal {proposal_id} was not found")
    return proposal


def _require_repo_permission(session: auth.Session, proposal: ActionProposal) -> None:
    repository = proposal.issue.repository.full_name
    if not config.get_settings().allows_repository(session.login, repository):
        raise HTTPException(status_code=403, detail=f"{session.login} may not act on {repository}", headers={"X-Error-Code": "repository_not_allowlisted"})


@router.get("/approvals")
def list_approvals(
    session: CurrentSession,
    db: DbSession,
    state: str | None = Query(default=None, max_length=32),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    approval_rules.expire_due(db)
    db.commit()
    query = db.query(ActionProposal)
    if state and state.lower() != "all":
        query = query.filter(ActionProposal.state == state.upper())
    total = query.count()
    rows = query.order_by(ActionProposal.id.desc()).offset(offset).limit(limit).all()
    counts: dict[str, int] = {}
    for row in db.query(ActionProposal).all():
        counts[row.state] = counts.get(row.state, 0) + 1
    visible = [proposals.serialize_proposal(p) for p in rows if config.get_settings().allows_repository(session.login, p.issue.repository.full_name)]
    return {"total": total, "limit": limit, "offset": offset, "counts": counts, "viewer": session.login, "items": visible}


@router.get("/approvals/{proposal_id}")
def get_approval(proposal_id: int, session: CurrentSession, db: DbSession) -> dict[str, Any]:
    proposal = _proposal_or_404(db, proposal_id)
    _require_repo_permission(session, proposal)
    approval_rules.expire_if_stale(db, proposal)
    return dashboard.approval_detail(db, proposal)


class ApproveRequest(BaseModel):
    action_ids: list[int] = Field(default_factory=list, max_length=20)
    note: str | None = Field(default=None, max_length=1000)


class NoteRequest(BaseModel):
    note: str | None = Field(default=None, max_length=1000)


class ActionEditRequest(BaseModel):
    payload: dict[str, Any] = Field(default_factory=dict)
    rationale: str | None = Field(default=None, max_length=500)


class FeedbackRequest(BaseModel):
    field: str = Field(min_length=1, max_length=64)
    corrected: str | None = Field(default=None, max_length=64)
    predicted: str | None = Field(default=None, max_length=64)
    note: str | None = Field(default=None, max_length=1000)


@router.post("/approvals/{proposal_id}/approve")
def approve_proposal(proposal_id: int, payload: ApproveRequest, request: Request, session: Guarded, db: DbSession) -> dict[str, Any]:
    proposal = _proposal_or_404(db, proposal_id)
    _require_repo_permission(session, proposal)
    approval_rules.expire_if_stale(db, proposal)
    if proposal.state != "PENDING":
        raise HTTPException(status_code=409, detail=f"Proposal {proposal.id} is {proposal.state} and cannot be approved", headers={"X-Error-Code": "invalid_transition"})
    try:
        proposals.approve(db, proposal, maintainer=session.login, action_ids=payload.action_ids, note=payload.note)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except approval_rules.TransitionError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message, headers={"X-Error-Code": exc.code}) from None
    audit.record(db, "approval.request_received", f"{session.login} approved actions {payload.action_ids} on proposal {proposal.id}", actor=session.login, actor_type="maintainer", repository=proposal.issue.repository.full_name, issue_number=proposal.issue.number, proposal_id=proposal.id, request_ip=_client_ip(request), user_agent=_user_agent(request))
    db.commit()
    return dashboard.approval_detail(db, proposal)


@router.post("/approvals/{proposal_id}/reject")
def reject_proposal(proposal_id: int, payload: NoteRequest, request: Request, session: Guarded, db: DbSession) -> dict[str, Any]:
    proposal = _proposal_or_404(db, proposal_id)
    _require_repo_permission(session, proposal)
    try:
        approval_rules.reject(db, proposal, maintainer=session.login, note=payload.note)
    except approval_rules.TransitionError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message, headers={"X-Error-Code": exc.code}) from None
    return dashboard.approval_detail(db, proposal)


@router.post("/approvals/{proposal_id}/revoke")
def revoke_proposal(proposal_id: int, payload: NoteRequest, request: Request, session: Guarded, db: DbSession) -> dict[str, Any]:
    proposal = _proposal_or_404(db, proposal_id)
    _require_repo_permission(session, proposal)
    try:
        approval_rules.revoke(db, proposal, maintainer=session.login, note=payload.note)
    except approval_rules.TransitionError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message, headers={"X-Error-Code": exc.code}) from None
    return dashboard.approval_detail(db, proposal)


@router.patch("/approvals/{proposal_id}/actions/{action_id}")
def edit_action(proposal_id: int, action_id: int, payload: ActionEditRequest, session: Guarded, db: DbSession) -> dict[str, Any]:
    proposal = _proposal_or_404(db, proposal_id)
    _require_repo_permission(session, proposal)
    try:
        proposals.edit_action(db, proposal, action_id=action_id, payload=payload.payload, rationale=payload.rationale, maintainer=session.login)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    return dashboard.approval_detail(db, proposal)


@router.delete("/approvals/{proposal_id}/actions/{action_id}")
def remove_action(proposal_id: int, action_id: int, session: Guarded, db: DbSession) -> dict[str, Any]:
    proposal = _proposal_or_404(db, proposal_id)
    _require_repo_permission(session, proposal)
    try:
        proposals.remove_action(db, proposal, action_id=action_id, maintainer=session.login)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    db.refresh(proposal)
    return dashboard.approval_detail(db, proposal)


@router.post("/approvals/{proposal_id}/execute")
def execute_approved(proposal_id: int, request: Request, session: Guarded, db: DbSession, payload: NoteRequest | None = None) -> dict[str, Any]:
    proposal = _proposal_or_404(db, proposal_id)
    _require_repo_permission(session, proposal)
    try:
        outcome = executor.execute_proposal(db, proposal, maintainer=session.login, client_factory=_app_client_factory(db))
    except executor.ExecutionBlocked as exc:
        # A refused execution attempt is still an attempt: record it so the audit trail
        # shows who tried to execute what and why nothing happened.
        audit.record(
            db,
            "approval.execute_refused",
            f"{session.login} tried to execute proposal {proposal.id}: refused ({exc.code})",
            actor=session.login,
            actor_type="maintainer",
            repository=proposal.issue.repository.full_name,
            issue_number=proposal.issue.number,
            proposal_id=proposal.id,
            detail={"code": exc.code, "status": exc.status, "message": exc.message[:500], "state": proposal.state},
            request_ip=_client_ip(request),
            user_agent=_user_agent(request),
        )
        db.commit()
        raise HTTPException(status_code=exc.status, detail=exc.message, headers={"X-Error-Code": exc.code}) from None
    audit.record(
        db,
        "approval.execute_requested",
        f"{session.login} requested execution of proposal {proposal.id}: {outcome.proposal_state}",
        actor=session.login,
        actor_type="maintainer",
        repository=proposal.issue.repository.full_name,
        issue_number=proposal.issue.number,
        proposal_id=proposal.id,
        detail={"state": outcome.proposal_state, "executed": len(outcome.executed), "failed": len(outcome.failed), "skipped": len(outcome.skipped)},
        request_ip=_client_ip(request),
        user_agent=_user_agent(request),
    )
    db.commit()
    detail = dashboard.approval_detail(db, proposal)
    detail["execution"] = {
        "proposal_state": outcome.proposal_state,
        "executed": outcome.executed,
        "failed": outcome.failed,
        "skipped": outcome.skipped,
        "error": outcome.error,
    }
    return detail


@router.post("/approvals/{proposal_id}/feedback")
def submit_feedback(proposal_id: int, payload: FeedbackRequest, session: Guarded, db: DbSession) -> dict[str, Any]:
    proposal = _proposal_or_404(db, proposal_id)
    _require_repo_permission(session, proposal)
    row = approval_rules.record_feedback(
        db,
        proposal,
        maintainer=session.login,
        field=payload.field,
        predicted=payload.predicted,
        corrected=payload.corrected,
        note=payload.note,
    )
    return {"id": row.id, "field": row.field, "predicted": row.predicted, "corrected": row.corrected, "maintainer": row.maintainer}


# ---- capability probe ---------------------------------------------------------------


def _app_client_factory(session: Session):
    """Builds the authenticated write client used by the executor (test seam).

    The executor calls the factory as `factory(installation_id, session)`; this lambda
    must accept both arguments (a one-argument lambda raised TypeError in production).
    """
    return lambda installation_id, _session=None: GitHubAppClient(installation_id, _session or session)


@router.get("/automation/capabilities")
def automation_capabilities() -> dict[str, Any]:
    settings = config.get_settings()
    return {"capabilities": settings.capabilities(), "allowed_action_kinds": sorted(config.ALLOWED_ACTION_KINDS), "prohibited_action_kinds": sorted(config.PROHIBITED_ACTION_KINDS), "proposal_ttl_minutes": settings.proposal_ttl_minutes}
