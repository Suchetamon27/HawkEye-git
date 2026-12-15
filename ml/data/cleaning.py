"""Text cleaning shared by dataset preparation and the prediction API (stdlib only)."""

from __future__ import annotations

import re
from collections import Counter

HTML_COMMENT = re.compile(r"<!--.*?-->", re.S)
HEADING_LINE = re.compile(r"^\s{0,3}#{1,6}\s+\S.*$")
BOLD_ONLY_LINE = re.compile(r"^\s*\*\*[^*\n]{1,100}\*\*\s*:?\s*$")
NO_RESPONSE = re.compile(r"^\s*_no response_\s*$", re.I)
CHECKBOX_LINE = re.compile(r"^\s*[-*]\s*\[[ xX]\]\s")
_TAGS = (
    r"bug|bugs|bug report|feature|feature request|feature-request|feat|enhancement|enh|new feature|"
    r"doc|docs|documentation|question|support|help|mnt|maint|api|tst|bld|perf|fix"
)
TITLE_PREFIX = re.compile(
    rf"^\s*(?:\[\s*(?:{_TAGS})\s*\]|\(\s*(?:{_TAGS})\s*\)|(?:{_TAGS})(?:\([^)]*\))?\s*[:\-–|]|"
    r"(?-i:BUG|ENH|DOC|DOCS|FEA|FEAT|MNT|MAINT|TST|BLD|PERF|API)\b)\s*",
    re.I,
)
TOKEN = re.compile(r"[^\W\d_]\w+")
FENCE = re.compile(r"^\s*(?:[-*+]\s+|\d+[.)]\s+)?(`{3,}|~{3,})")


def norm_line(line: str) -> str:
    return re.sub(r"\s+", " ", line.strip().lower())


def strip_title_prefix(title: str) -> tuple[str, str]:
    removed = []
    t = title or ""
    while True:
        m = TITLE_PREFIX.match(t)
        if not m or not m.group(0).strip():
            break
        removed.append(m.group(0).strip())
        t = t[m.end():]
    return t.strip(), " ".join(removed)


def strip_html_comments(text: str) -> tuple[str, int]:
    """Linear-time equivalent of `HTML_COMMENT.subn("", text)` (the regex is quadratic on unclosed `<!--`)."""
    out, i, n = [], 0, 0
    while (start := text.find("<!--", i)) >= 0:
        end = text.find("-->", start + 4)
        if end < 0:
            break
        out.append(text[i:start])
        i, n = end + 3, n + 1
    out.append(text[i:])
    return "".join(out), n


def structural_clean(body: str) -> tuple[list[tuple[str, bool]], Counter]:
    """Drop template structure; return (line, inside_code_fence) pairs and counts."""
    stats: Counter = Counter()
    text = body or ""
    text, n_comments = strip_html_comments(text)
    stats["html_comments"] += n_comments
    kept: list[tuple[str, bool]] = []
    fence = ""
    for line in text.replace("\r\n", "\n").split("\n"):
        m = FENCE.match(line)
        if fence:
            kept.append((line, True))
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence) and not line[m.end():].strip():
                fence = ""
        elif m:
            fence = m.group(1)
            kept.append((line, True))
        elif HEADING_LINE.match(line):
            stats["headings"] += 1
        elif BOLD_ONLY_LINE.match(line):
            stats["bold_label_lines"] += 1
        elif NO_RESPONSE.match(line):
            stats["no_response"] += 1
        elif CHECKBOX_LINE.match(line):
            stats["checkbox_lines"] += 1
        else:
            kept.append((line, False))
    return kept, stats


def finish_body(lines: list[tuple[str, bool]], boiler: set[str]) -> tuple[str, int]:
    out, removed = [], 0
    for x, code in lines:
        if not code and x.strip() and norm_line(x) in boiler:
            removed += 1
        else:
            out.append(x.rstrip())
    body = re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()
    return body, removed


def clean_issue(title: str, body: str, boiler: set[str] | frozenset[str] = frozenset()) -> dict[str, str]:
    """Apply the training-time cleaning to one issue (labels are never involved)."""
    title_clean, prefix = strip_title_prefix(title or "")
    lines, _ = structural_clean(body or "")
    body_clean, _ = finish_body(lines, set(boiler))
    return {"title_clean": title_clean, "body_clean": body_clean, "text_clean": (title_clean + "\n\n" + body_clean).strip(), "title_prefix_removed": prefix}
