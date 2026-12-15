"""Load the versioned classifier artifact and produce predictions with explanations."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import joblib
import numpy as np

from . import ROOT
from cleaning import clean_issue  # noqa: E402

METADATA_PATH = ROOT / "artifacts" / "triage_model_v1.json"
TOP_TERMS = 5


class ArtifactError(RuntimeError):
    pass


@dataclass(frozen=True)
class Prediction:
    candidate_category: str
    confidence: float
    probabilities: dict[str, float]
    top_terms: list[dict[str, Any]]
    text_clean: str


class TriageModel:
    def __init__(self, metadata_path: Path = METADATA_PATH):
        if not metadata_path.exists():
            raise ArtifactError(f"model metadata not found: {metadata_path}")
        self.metadata: dict[str, Any] = json.loads(metadata_path.read_text())
        path = ROOT / self.metadata["artifact"]["path"]
        if not path.exists():
            raise ArtifactError(f"model artifact not found: {path}")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != self.metadata["artifact"]["sha256"]:
            raise ArtifactError("model artifact sha256 does not match its metadata; refusing to load")
        payload = joblib.load(path)
        if payload["version"] != self.metadata["version"]:
            raise ArtifactError("artifact version does not match metadata")
        self.version: str = payload["version"]
        self.vectorizer = payload["vectorizer"]
        self.model = payload["model"]
        self.classes: list[str] = payload["classes"]
        self.threshold: float = payload["threshold"]
        self.coef: np.ndarray = payload["explain_coef"]
        self.boilerplate: dict[str, frozenset[str]] = {k: frozenset(v) for k, v in payload["boilerplate_by_repo"].items()}
        self.terms = self.vectorizer.get_feature_names_out()

    @property
    def training_repos(self) -> list[str]:
        return sorted(self.boilerplate)

    def clean(self, title: str, body: str, repo: str) -> dict[str, str]:
        return clean_issue(title, body, self.boilerplate.get(repo, frozenset()))

    def predict(self, title: str, body: str, repo: str) -> Prediction:
        text = self.clean(title, body, repo)["text_clean"]
        x = self.vectorizer.transform([text])
        proba = self.model.predict_proba(x)[0]
        k = int(np.argmax(proba))
        row = x.tocsr()
        contrib = row.data * self.coef[k, row.indices]
        order = np.argsort(-contrib, kind="stable")
        top = [{"term": str(self.terms[row.indices[j]]), "weight": round(float(contrib[j]), 4)} for j in order[:TOP_TERMS] if contrib[j] > 0]
        return Prediction(
            candidate_category=self.classes[k],
            confidence=round(float(proba[k]), 4),
            probabilities={c: round(float(p), 4) for c, p in zip(self.classes, proba)},
            top_terms=top,
            text_clean=text,
        )
