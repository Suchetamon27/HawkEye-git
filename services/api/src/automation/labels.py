"""Label mapping and validation.

Proposed labels are never invented strings: each one is either mapped from the
model's category through a configurable per-repository table and then checked
against the repository's *actual* labels fetched from GitHub, or dropped with a
recorded reason.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any, Callable

LOGGER = logging.getLogger(__name__)

# Defaults follow the repositories actually used by the Phase 1 crawl: the label
# names below are the ones those repositories use for each class (see
# ml/data/snapshots/v1/manifest.json -> strict_label_mapping).
DEFAULT_CATEGORY_LABELS: dict[str, dict[str, str]] = {
    "*": {
        "Bug": "bug",
        "Feature Request": "enhancement",
        "Documentation": "documentation",
        "Question/Support": "question",
    },
    "frappe/erpnext": {
        "Bug": "bug",
        "Feature Request": "Enhancement",
        "Documentation": "documentation",
        "Question/Support": "question",
    },
    "frappe/frappe": {
        "Bug": "bug",
        "Feature Request": "feature-request",
        "Documentation": "documentation",
        "Question/Support": "question",
    },
    "frappe/helpdesk": {
        "Bug": "bug",
        "Feature Request": "enhancement",
        "Documentation": "documentation",
        "Question/Support": "question",
    },
    "scikit-learn/scikit-learn": {
        "Bug": "Bug",
        "Feature Request": "Enhancement",
        "Documentation": "Documentation",
        "Question/Support": "Question",
    },
}

# Priority labels are opt-in per repository: a repository that does not use them
# simply has no entry, and no priority label can be proposed there.
DEFAULT_PRIORITY_LABELS: dict[str, dict[str, str]] = {
    "*": {},
    "frappe/erpnext": {"critical": "priority: critical", "high": "priority: high", "medium": "priority: medium", "low": "priority: low"},
}

MAX_LABEL_LENGTH = 50


def _load_override(env_name: str) -> dict[str, dict[str, str]] | None:
    raw = os.environ.get(env_name, "").strip()
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        LOGGER.warning("%s is not valid JSON; ignoring the override", env_name)
        return None
    if not isinstance(data, dict):
        return None
    out: dict[str, dict[str, str]] = {}
    for repo, mapping in data.items():
        if isinstance(mapping, dict):
            out[str(repo).lower()] = {str(k): str(v) for k, v in mapping.items()}
    return out


def category_label_map(repo: str) -> dict[str, str]:
    override = _load_override("HAWKEYE_CATEGORY_LABELS")
    table = override if override is not None else DEFAULT_CATEGORY_LABELS
    return {**table.get("*", {}), **table.get(repo.lower(), {})}


def priority_label_map(repo: str) -> dict[str, str]:
    override = _load_override("HAWKEYE_PRIORITY_LABELS")
    table = override if override is not None else DEFAULT_PRIORITY_LABELS
    return {**table.get("*", {}), **table.get(repo.lower(), {})}


def resolve_category_label(repo: str, category: str | None) -> str | None:
    if not category:
        return None
    label = category_label_map(repo).get(category)
    return label[:MAX_LABEL_LENGTH] if label else None


def resolve_priority_label(repo: str, level: str | None) -> str | None:
    if not level:
        return None
    label = priority_label_map(repo).get(level)
    return label[:MAX_LABEL_LENGTH] if label else None


LabelFetcher = Callable[[str], list[dict[str, Any]]]


def validate_against_repository(
    repo: str,
    labels: list[str],
    fetcher: LabelFetcher,
) -> dict[str, Any]:
    """Check proposed labels against the repository's real labels.

    Returns {"checked": bool, "available": [...], "valid": [...], "invalid": [...], "error": str|None}.
    When the label list cannot be fetched, `checked` is False and no label is
    proposed: the executor needs a verified label name, and guessing one would
    create labels or fail the write.
    """
    try:
        available = fetcher(repo)
    except Exception as exc:  # noqa: BLE001 - a failed lookup must not propose labels
        return {"checked": False, "available": [], "valid": [], "invalid": [], "error": str(exc)[:200]}
    names = {}
    for item in available or []:
        if isinstance(item, dict) and item.get("name"):
            names[str(item["name"]).lower()] = str(item["name"])
    valid, invalid = [], []
    for label in labels:
        canonical = names.get(label.lower())
        if canonical is None:
            invalid.append(label)
        else:
            valid.append(canonical)
    return {"checked": True, "available": sorted(names.values()), "valid": valid, "invalid": invalid, "error": None}
