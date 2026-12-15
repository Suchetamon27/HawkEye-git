"""Phase 1 baselines: majority class, Logistic Regression, calibrated LinearSVC.

Hyperparameters and the abstention threshold are chosen on the validation
split only; the test split is scored once per final model. Inputs are
``title_clean + body_clean`` only.

Usage:
    python ml/training/baselines.py
"""

from __future__ import annotations

import gzip
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import numpy as np
from sklearn.base import clone
from sklearn.calibration import CalibratedClassifierCV
from sklearn.dummy import DummyClassifier
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import confusion_matrix, f1_score, log_loss, precision_recall_fscore_support
from sklearn.svm import LinearSVC

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ml" / "data"))

from audit_repos import CLASSES  # noqa: E402
from prepare_dataset import DATASET, TRANSFER_REPOS  # noqa: E402

OUT = ROOT / "docs" / "phase1" / "baseline_metrics.json"
SEED = 0
BOOT = 1000
LR_C = [0.3, 1.0, 3.0, 10.0]
SVC_C = [0.03, 0.1, 0.3, 1.0]
ABSTAIN_GRID = [round(x, 2) for x in np.arange(0.30, 0.96, 0.05)]
ABSTAIN_TARGET_ACC = 0.90
ECE_BINS = 15


def load() -> list[dict[str, Any]]:
    with gzip.open(DATASET, "rt", encoding="utf-8") as fh:
        return [r for r in map(json.loads, fh) if not r["excluded"]]


def wilson(k: int, n: int, z: float = 1.96) -> list[float] | None:
    if n == 0:
        return None
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [round(c - h, 4), round(c + h, 4)]


def macro_f1(y: np.ndarray, p: np.ndarray, labels: list[str] = CLASSES) -> float:
    return float(f1_score(y, p, labels=labels, average="macro", zero_division=0))


def boot_ci(y: np.ndarray, p: np.ndarray) -> dict[str, list[float]]:
    rng = np.random.default_rng(SEED)
    n = len(y)
    f1s, accs = [], []
    for _ in range(BOOT):
        i = rng.integers(0, n, n)
        f1s.append(macro_f1(y[i], p[i]))
        accs.append(float((y[i] == p[i]).mean()))
    q = lambda v: [round(float(np.percentile(v, 2.5)), 4), round(float(np.percentile(v, 97.5)), 4)]  # noqa: E731
    return {"macro_f1_95ci": q(f1s), "accuracy_95ci": q(accs)}


def evaluate(y: np.ndarray, p: np.ndarray, ci: bool = True) -> dict[str, Any]:
    pr, rc, f1, sup = precision_recall_fscore_support(y, p, labels=CLASSES, zero_division=0)
    out = {
        "n": int(len(y)),
        "macro_f1": round(macro_f1(y, p), 4),
        "accuracy": round(float((y == p).mean()), 4),
        "per_class": {c: {"precision": round(float(pr[i]), 4), "recall": round(float(rc[i]), 4), "f1": round(float(f1[i]), 4), "support": int(sup[i])} for i, c in enumerate(CLASSES)},
        "confusion_matrix": {"labels": CLASSES, "rows_true_cols_pred": confusion_matrix(y, p, labels=CLASSES).tolist()},
    }
    if ci:
        out |= boot_ci(y, p)
    return out


def per_repo(y: np.ndarray, p: np.ndarray, repos: np.ndarray) -> dict[str, Any]:
    out = {}
    for repo in sorted(set(repos)):
        m = repos == repo
        present = [c for c in CLASSES if (y[m] == c).any()]
        k = int((y[m] == p[m]).sum())
        out[repo] = {
            "n": int(m.sum()),
            "accuracy": round(k / m.sum(), 4),
            "accuracy_95ci_wilson": wilson(k, int(m.sum())),
            "macro_f1_over_present_classes": round(macro_f1(y[m], p[m], present), 4),
            "present_classes": present,
            "recall": {c: {"n": int((y[m] == c).sum()), "recall": round(float((p[m][y[m] == c] == c).mean()), 4)} for c in present},
        }
    return out


def slice_report(p: np.ndarray, cls: str) -> dict[str, Any]:
    k = int((p == cls).sum())
    return {"n": int(len(p)), f"recall_{cls}": round(k / len(p), 4) if len(p) else None, "recall_95ci_wilson": wilson(k, len(p)), "predicted": dict(Counter(p.tolist()))}


def calibration(y: np.ndarray, proba: np.ndarray, classes: list[str]) -> dict[str, Any]:
    conf = proba.max(1)
    pred = np.array(classes)[proba.argmax(1)]
    correct = (pred == y).astype(float)
    bins = np.linspace(0, 1, ECE_BINS + 1)
    ece, table = 0.0, []
    for lo, hi in zip(bins[:-1], bins[1:]):
        m = (conf > lo) & (conf <= hi)
        if m.any():
            ece += m.mean() * abs(correct[m].mean() - conf[m].mean())
            table.append({"bin": [round(lo, 3), round(hi, 3)], "n": int(m.sum()), "mean_conf": round(float(conf[m].mean()), 4), "accuracy": round(float(correct[m].mean()), 4)})
    onehot = (np.array(classes)[None, :] == y[:, None]).astype(float)
    return {
        "ece_top1": round(float(ece), 4),
        "brier_multiclass": round(float(((proba - onehot) ** 2).sum(1).mean()), 4),
        "log_loss": round(float(log_loss(y, proba, labels=classes)), 4),
        "reliability": table,
    }


def selective(y: np.ndarray, proba: np.ndarray, classes: list[str], t: float) -> dict[str, Any]:
    conf = proba.max(1)
    pred = np.array(classes)[proba.argmax(1)]
    keep = conf >= t
    n_keep = int(keep.sum())
    return {
        "threshold": t,
        "coverage": round(n_keep / len(y), 4),
        "selective_accuracy": round(float((pred[keep] == y[keep]).mean()), 4) if n_keep else None,
        "selective_macro_f1": round(macro_f1(y[keep], pred[keep]), 4) if n_keep else None,
        "abstained_per_true_class": dict(Counter(y[~keep].tolist())),
    }


def choose_threshold(y_val: np.ndarray, proba_val: np.ndarray, classes: list[str]) -> float:
    for t in ABSTAIN_GRID:
        s = selective(y_val, proba_val, classes, t)
        if s["selective_accuracy"] is not None and s["selective_accuracy"] >= ABSTAIN_TARGET_ACC:
            return t
    return ABSTAIN_GRID[-1]


def top_features(model: LogisticRegression, vec: TfidfVectorizer, x_train: Any, repos_train: np.ndarray, k: int = 15) -> dict[str, Any]:
    names = vec.get_feature_names_out()
    present = (x_train > 0).tocsc()
    sk = repos_train == "scikit-learn/scikit-learn"
    out = {}
    for ci, c in enumerate(model.classes_):
        top = np.argsort(model.coef_[ci])[::-1][:k]
        rows = []
        for j in top:
            docs = present[:, j].nonzero()[0]
            rows.append({"feature": names[j], "coef": round(float(model.coef_[ci][j]), 3), "train_docs": int(len(docs)), "share_scikit_learn": round(float(sk[docs].mean()), 3) if len(docs) else None})
        out[c] = rows
    return out


def main() -> int:
    rows = load()
    data = defaultdict(list)
    for r in rows:
        data[r["split"]].append(r)
    arr = lambda rs, k: np.array([r[k] for r in rs])  # noqa: E731
    tr, va, te, tf = data["train"], data["val"], data["test"], data["frappe_doc_transfer"]
    vec = TfidfVectorizer(sublinear_tf=True, ngram_range=(1, 2), min_df=2, max_features=100_000, token_pattern=r"(?u)\b\w\w+\b")
    x_tr = vec.fit_transform(arr(tr, "text_clean"))
    x_va, x_te = vec.transform(arr(va, "text_clean")), vec.transform(arr(te, "text_clean"))
    x_tf = vec.transform(arr(tf, "text_clean")) if tf else None
    y_tr, y_va, y_te = arr(tr, "target"), arr(va, "target"), arr(te, "target")
    r_tr, r_te = arr(tr, "repo"), arr(te, "repo")
    frappe_q_te = np.isin(r_te, TRANSFER_REPOS) & (y_te == "Question/Support")

    results: dict[str, Any] = {
        "data": {"train": len(tr), "val": len(va), "test": len(te), "frappe_doc_transfer": len(tf), "features": int(x_tr.shape[1]),
                 "inputs": "title_clean + body_clean (TF-IDF 1-2 grams, fit on train only)"},
        "protocol": "C chosen by validation macro-F1; abstention threshold chosen on validation; test scored once per final model.",
        "models": {},
    }

    def make(name: str, c: float):
        if name == "logistic_regression":
            return LogisticRegression(C=c, class_weight="balanced", max_iter=3000, random_state=SEED)
        return CalibratedClassifierCV(LinearSVC(C=c, class_weight="balanced", random_state=SEED), method="sigmoid", cv=5)

    dummy = DummyClassifier(strategy="most_frequent").fit(x_tr, y_tr)
    results["models"]["majority_class"] = {"predicts": str(dummy.predict(x_te[:1])[0]), "val": evaluate(y_va, dummy.predict(x_va), ci=False), "test": evaluate(y_te, dummy.predict(x_te))}

    fitted = {}
    for name, grid in (("logistic_regression", LR_C), ("calibrated_linear_svc", SVC_C)):
        search = {}
        for c in grid:
            m = make(name, c).fit(x_tr, y_tr)
            search[c] = macro_f1(y_va, m.predict(x_va))
        best = max(search, key=lambda c: (search[c], -c))
        m = make(name, best).fit(x_tr, y_tr)
        fitted[name] = m
        classes = list(m.classes_)
        p_va, p_te = m.predict_proba(x_va), m.predict_proba(x_te)
        pred_te = np.array(classes)[p_te.argmax(1)]
        t = choose_threshold(y_va, p_va, classes)
        res = {
            "C_search_val_macro_f1": {str(k): round(v, 4) for k, v in search.items()},
            "C": best,
            "val": evaluate(y_va, np.array(classes)[p_va.argmax(1)], ci=False),
            "test": evaluate(y_te, pred_te),
            "test_per_repo": per_repo(y_te, pred_te, r_te),
            "frappe_question_support_test_slice": slice_report(pred_te[frappe_q_te], "Question/Support"),
            "calibration_test": calibration(y_te, p_te, classes),
            "abstention": {
                "rule": f"abstain when max probability < t; t = smallest grid value with validation selective accuracy >= {ABSTAIN_TARGET_ACC}",
                "val": selective(y_va, p_va, classes, t),
                "test": selective(y_te, p_te, classes, t),
                "test_risk_coverage_table": [selective(y_te, p_te, classes, g) for g in ABSTAIN_GRID],
            },
        }
        if x_tf is not None:
            p_tf = np.array(classes)[m.predict_proba(x_tf).argmax(1)]
            res["frappe_documentation_transfer"] = slice_report(p_tf, "Documentation")
            conf_tf = m.predict_proba(x_tf).max(1)
            res["frappe_documentation_transfer"]["abstained_at_t"] = int((conf_tf < t).sum())
        results["models"][name] = res

    lr = fitted["logistic_regression"]
    best_c = results["models"]["logistic_regression"]["C"]
    # Ablation: hold out every Frappe Question/Support issue from training, then score all of them.
    fq = lambda rs: np.array([r["repo"] in TRANSFER_REPOS and r["target"] == "Question/Support" for r in rs])  # noqa: E731
    keep = ~fq(tr)
    vec_abl = clone(vec)
    x_abl = vec_abl.fit_transform(arr(tr, "text_clean")[keep])
    abl = make("logistic_regression", best_c).fit(x_abl, y_tr[keep])
    all_fq = [r for r in tr + va + te if r["repo"] in TRANSFER_REPOS and r["target"] == "Question/Support"]
    p_fq = abl.predict(vec_abl.transform(arr(all_fq, "text_clean"))) if all_fq else np.array([])
    results["frappe_question_support_transfer_ablation"] = {
        "description": "LogisticRegression (same C) with vectorizer and model refit without any Frappe Question/Support issue; scored on all of them.",
        "train_question_support_examples": int((y_tr[keep] == "Question/Support").sum()),
        **slice_report(p_fq, "Question/Support"),
    }

    # Shortcut diagnostics
    repo_major = {repo: Counter(y_tr[r_tr == repo]).most_common(1)[0][0] for repo in set(r_tr)}
    p_repo = np.array([repo_major.get(x, Counter(y_tr).most_common(1)[0][0]) for x in r_te])
    repo_clf = LogisticRegression(C=best_c, class_weight="balanced", max_iter=3000, random_state=SEED).fit(x_tr, r_tr)
    p_r = repo_clf.predict(x_te)
    fam = lambda v: np.where(v == "scikit-learn/scikit-learn", "scikit-learn", "frappe")  # noqa: E731
    results["shortcut_diagnostics"] = {
        "repo_identity_only_classifier": {"rule": "predict the training-majority class of the issue's repo", "mapping": repo_major, "test": evaluate(y_te, p_repo)},
        "repo_predictability_from_text": {
            "four_repo_accuracy": round(float((p_r == r_te).mean()), 4),
            "frappe_vs_scikit_learn_accuracy": round(float((fam(p_r) == fam(r_te)).mean()), 4),
        },
        "lr_top_features": top_features(lr, vec, x_tr, r_tr),
    }
    OUT.write_text(json.dumps(results, indent=1) + "\n")
    for name in ("majority_class", "logistic_regression", "calibrated_linear_svc"):
        t = results["models"][name]["test"]
        print(name, t["macro_f1"], t.get("macro_f1_95ci"), t["accuracy"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
