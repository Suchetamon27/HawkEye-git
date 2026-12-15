"""Committed evidence served read-only: Phase 1/2 evaluation metrics and the Mode A demo snapshot."""

from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
MODEL_METADATA = ROOT / "artifacts" / "triage_model_v1.json"
BASELINE_METRICS = ROOT / "docs" / "phase1" / "baseline_metrics.json"
DUPLICATE_PROTOTYPE = ROOT / "docs" / "phase2" / "duplicate_prototype.json"
DEMO_SNAPSHOT = ROOT / "data" / "sample" / "erpnext_open_issues_v1.json"
DUPLICATE_INDEX = ROOT / "artifacts" / "duplicate_index_v1.joblib"


def _read(path: Path) -> tuple[Any, dict[str, str]]:
    raw = path.read_bytes()
    return json.loads(raw), {"path": str(path.relative_to(ROOT)), "sha256": hashlib.sha256(raw).hexdigest()}


def _file_hash(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    return [{"path": str(path.relative_to(ROOT)), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}]


def _summary(m: dict[str, Any]) -> dict[str, Any]:
    t = m["test"]
    out = {k: t.get(k) for k in ("n", "macro_f1", "macro_f1_95ci", "accuracy", "accuracy_95ci")}
    if "calibration_test" in m:
        out["calibration"] = {k: m["calibration_test"][k] for k in ("ece_top1", "brier_multiclass", "log_loss")}
    return out


@lru_cache(maxsize=1)
def model_metrics() -> dict[str, Any]:
    meta, meta_src = _read(MODEL_METADATA)
    base, base_src = _read(BASELINE_METRICS)
    dup, dup_src = _read(DUPLICATE_PROTOTYPE)
    models, svc = base["models"], base["models"]["calibrated_linear_svc"]
    shortcut = base["shortcut_diagnostics"]
    return {
        "model": {
            "version": meta["version"],
            "type": meta["model"]["type"],
            "classes": meta["model"]["classes"],
            "artifact": meta["artifact"],
            "training_data": meta["training_data"],
            "inputs": meta["inputs"],
        },
        "protocol": base["protocol"],
        "split_sizes": {k: base["data"][k] for k in ("train", "val", "test", "frappe_doc_transfer")},
        "comparison": [
            {"id": "majority_class", "name": "Majority class", **_summary(models["majority_class"])},
            {"id": "repo_identity_only", "name": "Repository identity only", **_summary(shortcut["repo_identity_only_classifier"])},
            {"id": "logistic_regression", "name": "Logistic Regression", **_summary(models["logistic_regression"])},
            {"id": "calibrated_linear_svc", "name": "Calibrated LinearSVC", **_summary(svc)},
        ],
        "selected_model": "calibrated_linear_svc",
        "test": {"per_class": svc["test"]["per_class"], "confusion_matrix": svc["test"]["confusion_matrix"]},
        "per_repo": svc["test_per_repo"],
        "abstention": {k: svc["abstention"][k] for k in ("rule", "val", "test")},
        "transfer": {
            "frappe_documentation": svc["frappe_documentation_transfer"],
            "frappe_question_support_ablation": base["frappe_question_support_transfer_ablation"],
        },
        "shortcut": {"repo_predictability_from_text": shortcut["repo_predictability_from_text"]},
        "duplicates": dup,
        "known_limitations": meta["known_limitations"],
        "sources": [meta_src, base_src, dup_src, *_file_hash(DUPLICATE_INDEX)],
    }


@lru_cache(maxsize=1)
def demo_snapshot() -> dict[str, Any]:
    data, src = _read(DEMO_SNAPSHOT)
    data["source_file"] = src
    return data
