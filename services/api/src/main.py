import threading
from functools import lru_cache
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, field_validator

from .triage import duplicates, policy
from .triage.missing_info import detect_missing
from .triage.model import ArtifactError, TriageModel
from .triage.urgency import score_urgency

app = FastAPI(title="HawkEye-git API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:5174",
        "http://127.0.0.1:5174",
    ],
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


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
