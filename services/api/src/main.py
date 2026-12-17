import asyncio
import logging
import os
import threading
from contextlib import asynccontextmanager
from functools import lru_cache
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, field_validator

from . import evidence, github_read
from .automation import config as automation_config
from .automation.api import router as automation_router
from .triage import duplicates, policy
from .triage.missing_info import detect_missing
from .triage.model import ArtifactError, TriageModel
from .triage.urgency import score_urgency

DEFAULT_CORS_ORIGINS = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:5174",
    "http://127.0.0.1:5174",
    "http://localhost:4173",
    "http://127.0.0.1:4173",
]


def cors_origins(value: str | None) -> list[str]:
    origins = [o.strip().rstrip("/") for o in (value or "").split(",") if o.strip()]
    return origins or DEFAULT_CORS_ORIGINS


@asynccontextmanager
async def lifespan(_: FastAPI):
    try:
        get_model()
        get_duplicate_index()
    except Exception:  # noqa: BLE001 - warm-up is best effort; requests surface the error as before
        logging.getLogger(__name__).exception("model or duplicate index warm-up failed")
    try:
        # Approval/audit tables. Best effort: the read-only triage endpoints must
        # keep working even if the database is unreachable.
        from .automation.api import ensure_database

        ensure_database()
    except Exception:  # noqa: BLE001
        logging.getLogger(__name__).exception("database schema check failed; approval endpoints will report the error")
    yield


app = FastAPI(title="HawkEye-git API", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=automation_config.get_settings().cors_origins,
    # GET/POST plus the two methods the approval editor needs (PATCH, DELETE).
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["*"],
    # Session cookies are required for the approval endpoints when the web app is
    # served from a different origin. Credentials are only granted to the listed origins.
    allow_credentials=True,
)

# Approval, webhook and audit routes (see docs/API_CONTRACT.md). Additive only:
# every pre-existing route above keeps its path, method and response shape.
app.include_router(automation_router)


_load_lock = threading.Lock()


@lru_cache(maxsize=1)
def _load_model() -> TriageModel:
    return TriageModel()


def get_model() -> TriageModel:
    with _load_lock:
        return _load_model()


@lru_cache(maxsize=1)
def _load_duplicate_index() -> duplicates.DuplicateIndex:
    index = duplicates.DuplicateIndex.load()
    if index is None:
        raise FileNotFoundError(duplicates.INDEX_PATH)
    return index


def get_duplicate_index() -> duplicates.DuplicateIndex | None:
    with _load_lock:
        try:
            return _load_duplicate_index()
        except FileNotFoundError:
            return None


def model_dep() -> TriageModel:
    try:
        return get_model()
    except ArtifactError as exc:
        raise HTTPException(status_code=503, detail=f"model unavailable: {exc}") from exc


class TriageRequest(BaseModel):
    title: str = Field(min_length=1, max_length=512)
    body: str = Field(default="", max_length=65_536)
    repo: str = Field(default="frappe/erpnext", pattern=r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
    issue_number: int | None = Field(default=None, ge=1, description="Excluded from duplicate candidates when given.")

    @field_validator("repo")
    @classmethod
    def _normalise_repo(cls, v: str) -> str:
        return v.lower()


class Classification(BaseModel):
    category: str | None
    candidate_category: str
    confidence: float
    threshold: float
    probabilities: dict[str, float]
    review_status: str
    review_reasons: list[str]
    warnings: list[str]
    explanation: dict[str, Any]


class TriageResponse(BaseModel):
    model_version: str
    repo: str
    classification: Classification
    urgency: dict[str, Any]
    missing_information: dict[str, Any]
    duplicates: dict[str, Any]


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "hawkeye-git-api", "version": "0.1.0"}


@app.get("/model")
def model_info(model: Annotated[TriageModel, Depends(model_dep)]) -> dict[str, Any]:
    return model.metadata


@app.post("/triage", response_model=TriageResponse)
def triage(
    req: TriageRequest,
    model: Annotated[TriageModel, Depends(model_dep)],
    index: Annotated[duplicates.DuplicateIndex | None, Depends(get_duplicate_index)],
) -> TriageResponse:
    return run_triage(req, model, index)


def run_triage(req: TriageRequest, model: TriageModel, index: duplicates.DuplicateIndex | None) -> TriageResponse:
    pred = model.predict(req.title, req.body, req.repo)
    decision = policy.review_decision(pred.candidate_category, pred.confidence, model.threshold, req.repo, model.training_repos)
    if index is None:
        dup = {"status": "index_unavailable", "candidates": [], "note": "Build it with ml/training/build_duplicate_index.py. " + duplicates.NOTE}
    else:
        dup = {"status": duplicates.STATUS, "candidates": index.search(req.repo, pred.text_clean, exclude_number=req.issue_number), "note": duplicates.NOTE}
    return TriageResponse(
        model_version=model.version,
        repo=req.repo,
        classification=Classification(
            category=decision["category"],
            candidate_category=pred.candidate_category,
            confidence=round(pred.confidence, 4),
            threshold=model.threshold,
            probabilities=pred.probabilities,
            review_status=decision["review_status"],
            review_reasons=decision["review_reasons"],
            warnings=decision["warnings"],
            explanation=policy.explanation(pred.candidate_category, pred.confidence, model.threshold, pred.top_terms, decision),
        ),
        urgency=score_urgency(req.title, req.body),
        missing_information=detect_missing(req.title, req.body, pred.text_clean, pred.candidate_category),
        duplicates=dup,
    )


@app.get("/model/metrics")
def model_metrics() -> dict[str, Any]:
    return evidence.model_metrics()


def _triage_issue(issue: dict[str, Any], model: TriageModel, index: duplicates.DuplicateIndex | None) -> dict[str, Any]:
    req = TriageRequest(title=issue["title"][:512] or "(untitled)", body=issue["body"][:65_536], repo=issue["repo"], issue_number=issue["number"])
    return run_triage(req, model, index).model_dump()


@app.get("/demo/issues")
def demo_issues(
    index: Annotated[duplicates.DuplicateIndex | None, Depends(get_duplicate_index)],
    limit: Annotated[int, Query(ge=1, le=github_read.MAX_REPO_ISSUES)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
    triage: bool = False,
) -> dict[str, Any]:
    snap = evidence.demo_snapshot()
    issues = snap["issues"][offset : offset + limit]
    model = model_dep() if triage else None
    return {
        "snapshot": {k: snap[k] for k in ("version", "repo", "fetched_at", "source", "total_open_at_fetch", "note", "source_file")},
        "total": len(snap["issues"]),
        "offset": offset,
        "limit": limit,
        "items": [{"issue": i, "triage": _triage_issue(i, model, index) if model else None} for i in issues],
    }


def _github_http_error(exc: github_read.GitHubError) -> HTTPException:
    headers = {"Retry-After": str(exc.retry_after)} if exc.retry_after is not None else None
    return HTTPException(status_code=exc.status, detail=exc.message, headers=headers)


@app.get("/github/issue")
async def github_issue(url: Annotated[str, Query(max_length=300)]) -> dict[str, Any]:
    try:
        repo, number = github_read.parse_issue_url(url)
        return await asyncio.to_thread(github_read.fetch_issue, repo, number)
    except github_read.GitHubError as exc:
        raise _github_http_error(exc) from None


@app.get("/github/repo-issues")
async def github_repo_issues(
    repo: Annotated[str, Query(max_length=140)],
    index: Annotated[duplicates.DuplicateIndex | None, Depends(get_duplicate_index)],
    limit: Annotated[int, Query(ge=1, le=github_read.MAX_REPO_ISSUES)] = 25,
    triage: bool = False,
) -> dict[str, Any]:
    try:
        result = await asyncio.to_thread(github_read.search_open_issues, repo, limit)
    except github_read.GitHubError as exc:
        raise _github_http_error(exc) from None
    model = model_dep() if triage else None
    items = result["items"]
    triaged = await asyncio.to_thread(lambda: [_triage_issue(i, model, index) if model else None for i in items])
    result["items"] = [{"issue": i, "triage": t} for i, t in zip(items, triaged)]
    return result
