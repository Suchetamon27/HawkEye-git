"""Train and version the Phase 2 triage classifier (calibrated LinearSVC).

Uses the Phase 1 v1 dataset and the hyperparameter (C) and abstention threshold
that Phase 1 selected on the validation split. The test split is scored once for
the metadata and is never used for selection. The script stops if the rebuilt
model does not match the Phase 1 numbers.

Usage:
    python ml/training/build_artifact.py
"""

from __future__ import annotations

import hashlib
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import scipy
import sklearn
from sklearn.calibration import CalibratedClassifierCV
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.svm import LinearSVC

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ml" / "data"))
sys.path.insert(0, str(ROOT / "ml" / "training"))

from baselines import OUT as BASELINE_JSON, SEED, choose_threshold, evaluate, load, selective  # noqa: E402
from cleaning import clean_issue  # noqa: E402
from prepare_dataset import DATASET, LEAKAGE_JSON, OUT_DIR  # noqa: E402

VERSION = "triage-v1"
ARTIFACT = ROOT / "artifacts" / "triage_model_v1.joblib"
METADATA = ROOT / "artifacts" / "triage_model_v1.json"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    base = json.loads(BASELINE_JSON.read_text())
    svc = base["models"]["calibrated_linear_svc"]
    c, threshold_p1 = svc["C"], svc["abstention"]["val"]["threshold"]
    boiler = json.loads(LEAKAGE_JSON.read_text())["boilerplate_lines_by_repo"]

    rows = load()
    by = defaultdict(list)
    for r in rows:
        by[r["split"]].append(r)
    tr, va, te = by["train"], by["val"], by["test"]

    mismatch = sum(clean_issue(r["title"], r["body"], boiler[r["repo"]])["text_clean"] != r["text_clean"] for r in rows)
    if mismatch:
        raise SystemExit(f"serving-time cleaning differs from dataset text_clean for {mismatch} rows")

    text = lambda rs: [r["text_clean"] for r in rs]  # noqa: E731
    lab = lambda rs: np.array([r["target"] for r in rs])  # noqa: E731
    vec = TfidfVectorizer(sublinear_tf=True, ngram_range=(1, 2), min_df=2, max_features=100_000, token_pattern=r"(?u)\b\w\w+\b")
    x_tr = vec.fit_transform(text(tr))
    if x_tr.shape[1] != base["data"]["features"]:
        raise SystemExit(f"feature count {x_tr.shape[1]} != Phase 1 {base['data']['features']}")
    model = CalibratedClassifierCV(LinearSVC(C=c, class_weight="balanced", random_state=SEED), method="sigmoid", cv=5).fit(x_tr, lab(tr))
    classes = [str(k) for k in model.classes_]

    p_va = model.predict_proba(vec.transform(text(va)))
    threshold = choose_threshold(lab(va), p_va, classes)
    if threshold != threshold_p1:
        raise SystemExit(f"validation threshold {threshold} != Phase 1 {threshold_p1}")
    p_te = model.predict_proba(vec.transform(text(te)))
    test = evaluate(lab(te), np.array(classes)[p_te.argmax(1)], ci=False)
    if test["macro_f1"] != svc["test"]["macro_f1"]:
        raise SystemExit(f"test macro-F1 {test['macro_f1']} != Phase 1 {svc['test']['macro_f1']}")

    # _stop_words_id caches id(stop_words), a memory address; dropping it keeps the pickle byte-reproducible.
    vec.__dict__.pop("_stop_words_id", None)
    coef = np.mean([cc.estimator.coef_ for cc in model.calibrated_classifiers_], axis=0)
    payload = {
        "version": VERSION,
        "vectorizer": vec,
        "model": model,
        "classes": classes,
        "threshold": threshold,
        "explain_coef": coef.astype(np.float32),
        "boilerplate_by_repo": {k: sorted(v) for k, v in boiler.items()},
    }
    ARTIFACT.parent.mkdir(exist_ok=True)
    joblib.dump(payload, ARTIFACT, compress=3)

    q = base["frappe_question_support_transfer_ablation"]
    d = svc["frappe_documentation_transfer"]
    meta: dict[str, Any] = {
        "version": VERSION,
        "artifact": {"path": str(ARTIFACT.relative_to(ROOT)), "sha256": sha256(ARTIFACT), "bytes": ARTIFACT.stat().st_size, "format": "joblib (pickle): load only after the sha256 check"},
        "training_data": {
            "dataset_sha256": sha256(DATASET),
            "manifest_sha256": sha256(OUT_DIR / "manifest.json"),
            "split_sizes": {"train": len(tr), "val": len(va), "test": len(te)},
        },
        "model": {"type": "CalibratedClassifierCV(LinearSVC, method=sigmoid, cv=5)", "C": c, "class_weight": "balanced", "features": int(x_tr.shape[1]), "classes": classes},
        "inputs": "title_clean + body_clean only (same cleaning as Phase 1). Labels, comments, assignees, state, closed_at and reactions are never inputs.",
        "abstention": {
            "threshold": threshold,
            "source": "Phase 1 validation split (smallest grid value with validation selective accuracy >= 0.90). Not tuned on test.",
            "val": selective(lab(va), p_va, classes, threshold),
            "test": selective(lab(te), p_te, classes, threshold),
        },
        "test": {"macro_f1": test["macro_f1"], "accuracy": test["accuracy"], "per_class_f1": {k: v["f1"] for k, v in test["per_class"].items()}},
        "known_limitations": {
            "question_support": f"Not learned. Test F1 {svc['test']['per_class']['Question/Support']['f1']}; Frappe Question/Support transfer {q['predicted'].get('Question/Support', 0)}/{q['n']}. Every Question/Support output is routed to human review.",
            "documentation": f"Domain shift. Frappe Documentation transfer recall {d['recall_Documentation']} (95% CI {d['recall_95ci_wilson']}); Documentation vocabulary is dominated by scikit-learn.",
            "generalisation": "Four-class generalisation across repositories is not demonstrated.",
            "explanations": "Top terms come from the mean of the 5 LinearSVC fold models (linear contributions), an approximation of the calibrated ensemble.",
        },
        "versions": {"python": sys.version.split()[0], "scikit-learn": sklearn.__version__, "numpy": np.__version__, "scipy": scipy.__version__, "joblib": joblib.__version__},
    }
    METADATA.write_text(json.dumps(meta, indent=1) + "\n")
    print(json.dumps({"sha256": meta["artifact"]["sha256"], "bytes": meta["artifact"]["bytes"], "threshold": threshold, "test_macro_f1": test["macro_f1"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
