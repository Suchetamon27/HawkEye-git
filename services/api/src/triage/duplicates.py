"""Duplicate-retrieval prototype: TF-IDF cosine search within one repository.

Not evaluated: no manually verified duplicate pairs exist yet, so no
Precision@5, Recall@5 or MRR is reported. The index is built from the
gitignored raw snapshot and is not committed.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable

import joblib
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer

from . import ROOT
from cleaning import clean_issue  # noqa: E402

INDEX_PATH = ROOT / "artifacts" / "duplicate_index_v1.joblib"
VERSION = "dup-prototype-v1"
STATUS = "prototype_not_evaluated"
NOTE = "Prototype. No manually verified duplicate pairs yet, so retrieval quality (Precision@5, Recall@5, MRR) is unmeasured."


def build_index(records: Iterable[dict[str, Any]], boilerplate: dict[str, Iterable[str]], min_df: int = 2) -> dict[str, Any]:
    seen, rows = set(), []
    for r in records:
        key = (r["repo"], int(r["number"]))
        if key in seen:
            continue
        seen.add(key)
        text = clean_issue(r["title"], r["body"] or "", frozenset(boilerplate.get(r["repo"], ())))["text_clean"]
        rows.append((r["repo"], int(r["number"]), r["html_url"], r["created_at"], text))
    rows.sort(key=lambda t: (t[0], t[1]))
    vec = TfidfVectorizer(sublinear_tf=True, ngram_range=(1, 2), min_df=min_df, max_features=100_000, token_pattern=r"(?u)\b\w\w+\b", dtype=np.float32)
    matrix = vec.fit_transform([t[4] for t in rows]).tocsr()
    vec.__dict__.pop("_stop_words_id", None)
    return {
        "version": VERSION,
        "vectorizer": vec,
        "matrix": matrix,
        "repos": np.array([t[0] for t in rows]),
        "numbers": np.array([t[1] for t in rows]),
        "urls": [t[2] for t in rows],
        "created_at": [t[3] for t in rows],
    }


class DuplicateIndex:
    def __init__(self, payload: dict[str, Any]):
        self.p = payload

    @classmethod
    def load(cls, path: Path = INDEX_PATH) -> "DuplicateIndex | None":
        return cls(joblib.load(path)) if path.exists() else None

    def __len__(self) -> int:
        return int(self.p["matrix"].shape[0])

    def search(self, repo: str, text_clean: str, k: int = 5, exclude_number: int | None = None) -> list[dict[str, Any]]:
        mask = self.p["repos"] == repo
        if exclude_number is not None:
            mask &= self.p["numbers"] != exclude_number
        idx = np.flatnonzero(mask)
        if not len(idx):
            return []
        q = self.p["vectorizer"].transform([text_clean])
        sims = (self.p["matrix"][idx] @ q.T).toarray().ravel()
        order = np.lexsort((self.p["numbers"][idx], -sims))[:k]
        return [
            {"repo": repo, "number": int(self.p["numbers"][idx[j]]), "url": self.p["urls"][idx[j]], "created_at": self.p["created_at"][idx[j]], "similarity": round(float(sims[j]), 4)}
            for j in order
            if sims[j] > 0
        ]
