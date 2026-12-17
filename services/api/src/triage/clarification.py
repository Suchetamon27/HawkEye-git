"""Deterministic clarification questions derived from the completeness checks.

One question per missing field, in a fixed order, so the same issue always gets
the same request. These are templates, not generated prose: nothing here needs
an LLM, and an LLM may only rephrase them (see `automation.llm_assist`).
"""

from __future__ import annotations

import re
from typing import Any

QUESTIONS: dict[str, str] = {
    "description": "Could you describe the issue in a few sentences? The current description is too short to triage.",
    "steps_to_reproduce": "Could you add the exact steps that reproduce this problem?",
    "expected_vs_actual": "What did you expect to happen, and what happened instead?",
    "version": "Which version of the software are you running?",
    "error_output_or_screenshot": "Could you paste the full error message or traceback, or attach a screenshot?",
    "problem_or_use_case": "What problem are you trying to solve, and how would this feature help?",
    "documentation_location": "Which documentation page or section does this concern? A link would help.",
    "unanswered_template_sections": "Some sections of the issue template were left as '_No response_' ({sections}). Could you fill them in?",
}
ORDER = [
    "description",
    "steps_to_reproduce",
    "expected_vs_actual",
    "error_output_or_screenshot",
    "version",
    "problem_or_use_case",
    "documentation_location",
    "unanswered_template_sections",
]


def build_questions(missing_information: dict[str, Any]) -> list[dict[str, Any]]:
    """[{field, question, severity}] ordered by importance, no duplicates."""
    by_field: dict[str, dict[str, Any]] = {}
    for item in missing_information.get("missing", []):
        field = str(item.get("field", ""))
        if field and field not in by_field:
            by_field[field] = item
    out: list[dict[str, Any]] = []
    for field in [*ORDER, *sorted(set(by_field) - set(ORDER))]:
        item = by_field.get(field)
        if item is None:
            continue
        template = QUESTIONS.get(field, "Could you add the '{field}' information to the issue?")
        question = template
        if "{sections}" in template:
            sections = _sections_from_message(str(item.get("message", "")))
            question = template.format(sections=sections or "see the message below")
        out.append({"field": field, "question": question, "severity": item.get("severity", "recommended")})
    return out


def _sections_from_message(message: str) -> str:
    match = re.search(r"'_No response_':\s*(.+?)\.?$", message)
    return match.group(1) if match else ""
