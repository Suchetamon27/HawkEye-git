"""Review policy: when the classifier may assign a category and when a human must decide."""

from __future__ import annotations

from typing import Any

AUTO = "auto_triaged"
REVIEW = "needs_human_review"
QUESTION = "Question/Support"
DOCUMENTATION = "Documentation"
DOC_IN_DOMAIN_REPO = "scikit-learn/scikit-learn"


def review_decision(candidate: str, confidence: float, threshold: float, repo: str, training_repos: list[str]) -> dict[str, Any]:
    """Return category (None when withheld), review status, reasons and warnings.

    Question/Support is never assigned automatically: the model did not learn it
    (test F1 0.0, Frappe transfer 0/141). Low-confidence outputs use the Phase 1
    validation threshold.
    """
    reasons, warnings = [], []
    if candidate == QUESTION:
        reasons.append("question_support_abstention")
    if confidence < threshold:
        reasons.append("low_confidence")
    if candidate == DOCUMENTATION and repo != DOC_IN_DOMAIN_REPO:
        warnings.append("documentation_domain_shift")
    if repo not in training_repos:
        warnings.append("repository_not_in_training_corpus")
    status = REVIEW if reasons else AUTO
    return {"category": candidate if status == AUTO else None, "review_status": status, "review_reasons": reasons, "warnings": warnings}


MESSAGES = {
    "question_support_abstention": "Question/Support is not assigned automatically; the model has not learned this class (Frappe transfer 0/141).",
    "low_confidence": "Confidence is below the validation-derived threshold.",
    "documentation_domain_shift": "Documentation was learned mostly from scikit-learn issues; recall on Frappe Documentation was 0.14.",
    "repository_not_in_training_corpus": "This repository was not in the training data; template cleaning is limited and accuracy is unknown.",
}


def explanation(candidate: str, confidence: float, threshold: float, top_terms: list[dict[str, Any]], decision: dict[str, Any]) -> dict[str, Any]:
    terms = ", ".join(f"'{t['term']}'" for t in top_terms)
    parts = [f"Model's top class is {candidate} with confidence {confidence:.4f} (threshold {threshold:.2f})."]
    parts.append(f"Terms that most support it: {terms}." if terms else "No known vocabulary terms support it; the score comes from the model's bias terms.")
    parts += [MESSAGES[r] for r in decision["review_reasons"] + decision["warnings"]]
    return {"method": "linear_term_contributions", "top_terms": top_terms, "summary": " ".join(parts)}
