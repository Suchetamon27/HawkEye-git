"""Explainable weighted priority recommendation.

This is a hand-specified weighted score, **not** a trained model: there are no
reliable priority labels to train on (priority labels cover 0.5-3.8% of Frappe
issues), so nothing here is fitted or validated against ground truth.

    P = 0.35 * S + 0.30 * I + 0.20 * U + 0.15 * B      (each component 0..1)
    score = 100 * P

Components are deliberately separate and independently explainable:

* S - severity: how damaging the failure is (security, data loss, financial
  integrity, crashes, regressions).
* I - impact: how many users/environments are affected.
* U - urgency: the existing rules-based urgency score / 100 (same keywords, so
  the two views never disagree about the matched evidence).
* B - blocking: whether work is blocked and whether a workaround exists.
"""

from __future__ import annotations

import re
from typing import Any

from .urgency import score_urgency

METHOD = "weighted_rules_v1"
IS_ML_MODEL = False
WEIGHTS: dict[str, float] = {"severity": 0.35, "impact": 0.30, "urgency": 0.20, "blocking": 0.15}
LEVELS: list[tuple[float, str]] = [(70.0, "critical"), (50.0, "high"), (30.0, "medium"), (0.0, "low")]
NOTE = (
    "Weighted heuristic (not an ML model, not validated): priority labels are too sparse to train or test on. "
    "Components are keyword-rule scores; treat the level as a suggestion for the maintainer."
)

# Base severity from the issue category, then add severity rules.
CATEGORY_SEVERITY = {"Bug": 0.40, "Feature Request": 0.20, "Documentation": 0.10, "Question/Support": 0.15}

SEVERITY_RULES: list[tuple[str, float, re.Pattern[str]]] = [
    ("security", 0.50, re.compile(r"\b(security|vulnerab\w*|xss|csrf|sql injection|cve-\d{4}-\d+|privilege escalation|exploit\w*|unauthori[sz]ed access|data leak\w*)\b", re.I)),
    ("data_loss", 0.45, re.compile(r"\b(data loss|lost (?:all |my |the |our )?data|data (?:is |was |got )?(?:deleted|lost|corrupt\w*)|corrupt\w*|wiped)\b", re.I)),
    ("financial_integrity", 0.30, re.compile(r"\b(?:wrong|incorrect|mismatch\w*|duplicated?) (?:amount|total|tax|balance|ledger|gl entr\w*|valuation|stock value|payment\w*|invoice\w*)\b", re.I)),
    ("outage_or_crash", 0.30, re.compile(r"\b(crash\w*|internal server error|500 error|(?:site|server|system) (?:is )?down|not loading|white screen|blank page|out of memory|segmentation fault|segfault)\b", re.I)),
    ("regression", 0.15, re.compile(r"\b(regression|after (?:the )?(?:update|upgrad\w*|migrat\w*)|used to work|worked (?:fine )?(?:before|previously))\b", re.I)),
]

IMPACT_RULES: list[tuple[str, float, re.Pattern[str]]] = [
    ("production_environment", 0.45, re.compile(r"\b(in production|production (?:site|server|system|environment)|live (?:site|system|server))\b", re.I)),
    ("all_users", 0.35, re.compile(r"\b(all users|every(?:one|body)|all (?:our )?customers|company[- ]wide|entire (?:team|company|organisation|organization))\b", re.I)),
    ("multiple_users_or_sites", 0.20, re.compile(r"\b(multiple (?:users|companies|customers|sites)|several users|many users|our team|our company|reported by (?:multiple|customers))\b", re.I)),
    ("blocks_onboarding_or_work", 0.15, re.compile(r"\b(cannot (?:use|work|proceed)|unable to (?:use|work)|no workaround|workaround)\b", re.I)),
    ("single_user_report", 0.05, re.compile(r"\b(on my (?:machine|laptop|local)|locally|trying out|evaluating)\b", re.I)),
]

BLOCKING_RULES: list[tuple[str, float, re.Pattern[str]]] = [
    ("blocker", 0.70, re.compile(r"\b(blocker|show-?stopper|no workaround|cannot proceed)\b", re.I)),
    ("blocking", 0.50, re.compile(r"\b(blocking|blocked)\b", re.I)),
    ("urgent_request", 0.30, re.compile(r"\b(urgent\w*|as soon as possible|asap|critical for)\b", re.I)),
]


def _component(rules: list[tuple[str, float, re.Pattern[str]]], text: str, base: float = 0.0) -> tuple[float, list[dict[str, Any]]]:
    score, evidence = base, []
    for name, points, pattern in rules:
        match = pattern.search(text)
        if match:
            score += points
            evidence.append({"rule": name, "points": points, "match": match.group(0)[:80]})
    return min(1.0, round(score, 4)), evidence


def score_priority(title: str, body: str, category: str, *, urgency: dict[str, Any] | None = None) -> dict[str, Any]:
    """Return the priority recommendation with per-component evidence.

    `category` is the model's top candidate: the score is always computed, but a
    category that was withheld for human review is labelled as such so nobody
    mistakes the score for a settled classification.
    """
    text = f"{title or ''}\n{body or ''}"
    urgency = urgency if urgency is not None else score_urgency(title, body)

    severity, severity_evidence = _component(SEVERITY_RULES, text, CATEGORY_SEVERITY.get(category, 0.25))
    impact, impact_evidence = _component(IMPACT_RULES, text)
    urgency_score = min(1.0, round(float(urgency.get("score", 0)) / 100.0, 4))
    blocking, blocking_evidence = _component(BLOCKING_RULES, text)

    components = {
        "severity": severity,
        "impact": impact,
        "urgency": urgency_score,
        "blocking": blocking,
    }
    contributions = {name: round(WEIGHTS[name] * components[name], 4) for name in WEIGHTS}
    score = round(100.0 * sum(contributions.values()), 1)
    level = next(lvl for cut, lvl in LEVELS if score >= cut)

    evidence = [
        *[{"component": "severity", **e} for e in severity_evidence],
        *[{"component": "impact", **e} for e in impact_evidence],
        *[{"component": "urgency", "rule": s["rule"], "points": round(s["points"] / 100.0, 4), "match": s["evidence"]} for s in urgency.get("signals", [])],
        *[{"component": "blocking", **e} for e in blocking_evidence],
    ]
    return {
        "method": METHOD,
        "is_ml_model": IS_ML_MODEL,
        "weights": dict(WEIGHTS),
        "scale": "components 0-1; score = 100 * (0.35*S + 0.30*I + 0.20*U + 0.15*B)",
        "score": score,
        "recommended_priority": level,
        "components": components,
        "contributions": contributions,
        "category_used": category,
        "evidence": evidence,
        "explanation": explain(score, level, components, contributions, category),
        "note": NOTE,
    }


def explain(score: float, level: str, components: dict[str, float], contributions: dict[str, float], category: str) -> str:
    parts = [f"{name} {components[name]:.2f} x {WEIGHTS[name]:.2f} = {contributions[name]:.3f}" for name in WEIGHTS]
    return (
        f"Priority score {score:.1f}/100 -> recommended '{level}'. "
        f"Components: {', '.join(parts)}. "
        f"Severity starts from the category '{category}' and rises with severity keywords; urgency reuses the rules-based urgency score. "
        "Heuristic weights, not fitted to data."
    )
