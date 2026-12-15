"""Explainable rules-based urgency score. Not a trained model and not validated against priority labels."""

from __future__ import annotations

import re
from typing import Any

METHOD = "rules_v1"
RULES: list[tuple[str, int, re.Pattern[str]]] = [
    ("security", 40, re.compile(r"\b(security|vulnerab\w*|xss|csrf|sql injection|cve-\d{4}-\d+|privilege escalation|exploit\w*|unauthori[sz]ed access|data leak\w*)\b", re.I)),
    ("data_loss", 35, re.compile(r"\b(data loss|lost (?:all |my |the |our )?data|data (?:is |was |got )?(?:deleted|lost|corrupt\w*)|corrupt\w*|wiped)\b", re.I)),
    ("financial_integrity", 25, re.compile(r"\b(?:wrong|incorrect|mismatch\w*|duplicated?) (?:amount|total|tax|balance|ledger|gl entr\w*|valuation|stock value|payment\w*|invoice\w*)\b|\b(?:ledger|balance sheet|trial balance) (?:mismatch\w*|not matching|incorrect)\b", re.I)),
    ("outage_or_crash", 25, re.compile(r"\b(crash\w*|internal server error|500 error|(?:site|server|system) (?:is )?down|(?:cannot|can't|can not|unable to) (?:log ?in|access|open|start)|not loading|white screen|blank page|out of memory|segmentation fault|segfault)\b", re.I)),
    ("blocking", 15, re.compile(r"\b(blocker|blocking|blocked|show-?stopper|urgent|cannot proceed|no workaround)\b", re.I)),
    ("regression", 15, re.compile(r"\b(regression|after (?:the )?(?:update|upgrad\w*|migrat\w*)|used to work|worked (?:fine )?(?:before|previously))\b", re.I)),
    ("production_impact", 10, re.compile(r"\b(in production|production (?:site|server|system|environment)|live (?:site|system|server)|customers? (?:are |is )?affected|all users)\b", re.I)),
    ("error_evidence", 10, re.compile(r"traceback \(most recent call last\)|\b\w+(?:Error|Exception):|\bstack ?trace\b")),
]
LEVELS = [(60, "critical"), (35, "high"), (15, "medium"), (0, "low")]
NOTE = "Heuristic keyword rules. Not validated: priority labels cover only 0.5-3.8% of Frappe issues, so no ground truth exists."


def score_urgency(title: str, body: str) -> dict[str, Any]:
    text = f"{title or ''}\n{body or ''}"
    signals = []
    for name, points, pattern in RULES:
        m = pattern.search(text)
        if m:
            signals.append({"rule": name, "points": points, "evidence": m.group(0)[:80]})
    score = min(100, sum(s["points"] for s in signals))
    level = next(lvl for cut, lvl in LEVELS if score >= cut)
    return {"method": METHOD, "score": score, "level": level, "signals": signals, "note": NOTE}
