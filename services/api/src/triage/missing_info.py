"""Deterministic missing-information checks on the cleaned issue text."""

from __future__ import annotations

import re
from typing import Any

from cleaning import BOLD_ONLY_LINE, HEADING_LINE, NO_RESPONSE, TOKEN, strip_html_comments  # noqa: E402

METHOD = "rules_v1"
MIN_DESCRIPTION_TOKENS = 10

STEPS = re.compile(r"\b(steps? to reproduce|to reproduce|reproduc\w*|steps?)\b|^\s*(?:\d+[.)]|[-*])\s+\S", re.I | re.M)
EXPECTED = re.compile(r"\b(expected|actual(?:ly)?|should|instead|supposed to)\b", re.I)
VERSION = re.compile(r"\b(version|v\d+(?:\.\d+)*|\d+\.\d+(?:\.\d+)?)\b", re.I)
EVIDENCE = re.compile(r"traceback|\berror\b|exception|stack ?trace|screenshot|screen recording|!\[|\.(?:png|jpe?g|gif|mp4)\b", re.I)
USE_CASE = re.compile(r"\b(use case|problem|because|so that|in order to|currently|need|would like|want|workflow)\b", re.I)
DOC_LOCATION = re.compile(r"https?://|\bdocs?\b|documentation|docstring|user guide|\bpage\b|\bsection\b|tutorial|example", re.I)

CHECKS: dict[str, list[tuple[str, str, re.Pattern[str], str]]] = {
    "Bug": [
        ("steps_to_reproduce", "required", STEPS, "Add the steps that reproduce the problem."),
        ("expected_vs_actual", "required", EXPECTED, "Describe the expected and the actual behaviour."),
        ("version", "recommended", VERSION, "State the version of the software affected."),
        ("error_output_or_screenshot", "recommended", EVIDENCE, "Attach the error message, traceback or a screenshot."),
    ],
    "Feature Request": [
        ("problem_or_use_case", "required", USE_CASE, "Explain the problem or use case behind the request."),
    ],
    "Documentation": [
        ("documentation_location", "required", DOC_LOCATION, "Link or name the documentation page or section."),
    ],
    "Question/Support": [
        ("version", "recommended", VERSION, "State the version of the software you are using."),
    ],
}


def unanswered_sections(body: str) -> list[str]:
    """Template sections whose only answer is GitHub's `_No response_` placeholder."""
    out, heading = [], None
    for line in (body or "").splitlines():
        if HEADING_LINE.match(line) or BOLD_ONLY_LINE.match(line):
            heading = _heading_name(line)
        elif NO_RESPONSE.match(line) and heading:
            out.append(heading)
            heading = None
    return out


def _heading_name(line: str) -> str:
    return line.strip().lstrip("#").strip().strip("*").strip().rstrip(":").strip()


def answered_headings(body: str, text_clean: str) -> list[str]:
    """Section headings followed by reporter content that survived cleaning.

    Cleaning drops headings, so checks also look here. A line counts as an answer only if it
    is still in `text_clean`, so checklists, placeholders and repository boilerplate do not.
    """
    kept = {line.strip() for line in text_clean.splitlines() if line.strip()}
    out, heading = [], None
    for line in strip_html_comments(body or "")[0].splitlines():
        if HEADING_LINE.match(line) or BOLD_ONLY_LINE.match(line):
            heading = _heading_name(line)
        elif heading and line.strip() in kept:
            out.append(heading)
            heading = None
    return out


def detect_missing(title: str, body: str, text_clean: str, category: str) -> dict[str, Any]:
    missing = []
    if len(TOKEN.findall(text_clean)) < MIN_DESCRIPTION_TOKENS:
        missing.append({"field": "description", "severity": "required", "message": f"The description has fewer than {MIN_DESCRIPTION_TOKENS} words after template text is removed."})
    answered = answered_headings(body, text_clean)
    for field, severity, pattern, message in CHECKS.get(category, []):
        if not pattern.search(text_clean) and not any(pattern.search(h) for h in answered):
            missing.append({"field": field, "severity": severity, "message": message})
    missing_fields = {m["field"] for m in missing}
    checks = [{"field": f, "severity": sev, "status": "missing" if f in missing_fields else "present"} for f, sev in [("description", "required")] + [(c[0], c[1]) for c in CHECKS.get(category, [])]]
    listed = {c["field"] for c in checks}
    for field in dict.fromkeys(c[0] for cat in CHECKS.values() for c in cat):
        if field not in listed:
            checks.append({"field": field, "severity": None, "status": "not_applicable"})
    sections = unanswered_sections(body)
    if sections:
        missing.append({"field": "unanswered_template_sections", "severity": "recommended", "message": "Template sections left as '_No response_': " + ", ".join(sections) + "."})
    return {
        "method": METHOD,
        "category_checked": category,
        "complete": not any(m["severity"] == "required" for m in missing),
        "missing": missing,
        "checks": checks,
    }
