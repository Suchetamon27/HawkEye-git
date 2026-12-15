"""Phase 0 dataset feasibility audit for HawkEye-git.

Budget-aware, read-only GitHub API probes (stdlib only). Every request is
counted against a hard cap; the full plan is printed before execution and any
planned call that would exceed the cap is recorded as ``not executed (budget)``.

Usage:
    python ml/data/audit_repos.py --max-calls 150
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

API = "https://api.github.com"
PRIMARY = "frappe/erpnext"
SUPPLEMENTS = ["frappe/frappe", "frappe/helpdesk"]
FALLBACKS = ["vitejs/vite", "scikit-learn/scikit-learn", "fastapi/fastapi", "pandas-dev/pandas"]
CLASSES = ["Bug", "Feature Request", "Documentation", "Question/Support"]
FALLBACK_MIN_UNIQUE = 100
SPLIT = (0.70, 0.15, 0.15)
MIN_PER_CLASS_PER_EVAL_SPLIT = 30
SHORT_BODY_CHARS = 50
CORE_MIN_REMAINING = 10
SEARCH_MIN_REMAINING = 10
SEARCH_GAP_AUTH = 3.0  # 20 req/min, leaving >= 10 of the 30/min authenticated Search quota
SEARCH_GAP_ANON = 6.5
MAX_RATE_WAIT = 90.0
SAMPLE_EXAMPLES = 15
TEMPLATE_DIR = ".github/ISSUE_TEMPLATE"

_PREFIX = r"(?:(?:type|kind|t|category|issue[ _-]?type)\s*[:/_-]\s*)?"
STRICT_PATTERNS = {
    "Bug": re.compile(rf"^{_PREFIX}(?:bug|bugs|bug report|defect)$"),
    "Feature Request": re.compile(
        rf"^{_PREFIX}(?:feature|features|feature request|feature-request|"
        r"new feature|enhancement)$"
    ),
    "Documentation": re.compile(rf"^{_PREFIX}(?:documentation|docs|doc)$"),
    "Question/Support": re.compile(rf"^{_PREFIX}(?:question|support)$"),
}
BROAD_TAXONOMY = re.compile(
    r"bug|defect|feat|enhanc|doc|question|support|help|usage", re.I
)
PRIORITY = re.compile(
    r"priority|severity|\bsev\b|\bp[0-4]\b|critical|urgent|blocker|"
    r"\bhigh\b|\bmedium\b|\blow\b",
    re.I,
)
DUPLICATE = re.compile(r"\bduplicates?\b|\bdupe?\b", re.I)
ISSUE_REF = re.compile(r"(?<![\w/])#\d+\b")
DUP_REF = re.compile(r"duplicate\s+of\s+(?:\S+)?#\d+", re.I)
CLOSES_REF = re.compile(r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s+(?:\S+)?#\d+", re.I)
HEADING = re.compile(r"^#{1,6}\s+(.+?)\s*$", re.M)


def normalise(label: str) -> str:
    return re.sub(r"\s+", " ", label.strip().lower())


def strict_class(label: str) -> str | None:
    name = normalise(label)
    for cls, pattern in STRICT_PATTERNS.items():
        if pattern.match(name):
            return cls
    return None


def classify_labels(labels: list[dict[str, Any]]) -> dict[str, Any]:
    strict: dict[str, list[str]] = {c: [] for c in CLASSES}
    ambiguous, priority, duplicate, excluded = [], [], [], []
    for item in labels:
        name = item["name"]
        cls = strict_class(name)
        if cls:
            strict[cls].append(name)
        elif DUPLICATE.search(name):
            duplicate.append(name)
        elif PRIORITY.search(name):
            priority.append(name)
        elif BROAD_TAXONOMY.search(name):
            ambiguous.append(name)
        else:
            excluded.append(name)
    return {
        "strict": strict,
        "ambiguous_taxonomy_like": ambiguous,
        "priority_like": priority,
        "duplicate_like": duplicate,
        "excluded_other": excluded,
    }


def final_count(data: dict[str, Any]) -> int | None:
    """Search total_count, or None when GitHub flags the search as incomplete."""
    return None if data.get("incomplete_results") else data["total_count"]


def quote_label(name: str) -> str:
    return '"' + name.replace('"', '\\"') + '"'


def strict_class_query(repo: str, cls: str, strict: dict[str, list[str]]) -> str:
    include = ",".join(quote_label(n) for n in strict[cls])
    exclude = " ".join(
        f"-label:{quote_label(n)}"
        for other, names in strict.items()
        if other != cls
        for n in names
    )
    return f"repo:{repo} is:issue label:{include} {exclude}".strip()


def label_query(repo: str, label: str) -> str:
    return f"repo:{repo} is:issue label:{quote_label(label)}"


def parse_issue_form(text: str) -> dict[str, Any]:
    """Extract fields from a GitHub issue-form YAML without a YAML dependency."""
    top = {}
    for key in ("name", "description", "title"):
        m = re.search(rf"^{key}:\s*(.+)$", text, re.M)
        if m:
            top[key] = m.group(1).strip().strip("'\"")
    labels_m = re.search(r"^labels:\s*(.*)$", text, re.M)
    auto_labels: list[str] = []
    if labels_m:
        inline = labels_m.group(1).strip()
        if inline.startswith("["):
            auto_labels = [x.strip().strip("'\"") for x in inline.strip("[]").split(",") if x.strip()]
        elif inline:
            auto_labels = [inline.strip("'\"")]
        else:
            rest = text[labels_m.end():].splitlines()
            for line in rest[1:] if rest and not rest[0].strip() else rest:
                m = re.match(r"^\s+-\s*(.+)$", line)
                if not m:
                    break
                auto_labels.append(m.group(1).strip().strip("'\""))
    fields = []
    chunks = re.split(r"^\s*-\s*type:\s*", text, flags=re.M)[1:]
    for chunk in chunks:
        ftype = chunk.splitlines()[0].strip()
        label_m = re.search(r"^\s*label:\s*(.+)$", chunk, re.M)
        id_m = re.search(r"^\s*id:\s*(\S+)", chunk, re.M)
        fields.append(
            {
                "type": ftype,
                "id": id_m.group(1) if id_m else None,
                "label": label_m.group(1).strip().strip("'\"") if label_m else None,
                "required": bool(re.search(r"^\s*required:\s*true\b", chunk, re.M)),
            }
        )
    return {"format": "issue_form", **top, "auto_labels": auto_labels, "fields": fields}


def parse_markdown_template(text: str) -> dict[str, Any]:
    front = {}
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n", text, re.S)
    body = text
    if m:
        body = text[m.end():]
        for line in m.group(1).splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                front[k.strip()] = v.strip().strip("'\"")
    headings = [h.strip() for h in re.findall(r"^#{1,6}\s+(.+)$", body, re.M)]
    bold = [b.strip() for b in re.findall(r"^\*\*(.+?)\*\*", body, re.M)]
    return {"format": "markdown", "front_matter": front, "headings": headings, "bold_prompts": bold}


def sample_quality(items: list[dict[str, Any]]) -> dict[str, Any]:
    issues = [i for i in items if "pull_request" not in i]
    n = len(issues)
    pct = (lambda k: round(100.0 * k / n, 1) if n else None)
    short = sum(1 for i in issues if len((i.get("body") or "").strip()) < SHORT_BODY_CHARS)
    empty = sum(1 for i in issues if not (i.get("body") or "").strip())
    zero_labels = sum(1 for i in issues if not i.get("labels"))
    label_counts: dict[str, int] = {}
    strict_counts = {c: 0 for c in CLASSES}
    unmappable = conflicts = dup_labelled = ref_any = dup_phrase = closes_phrase = 0
    non_taxonomy_only = with_heading = 0
    headings: dict[str, int] = {}
    for i in issues:
        names = [lab["name"] for lab in i.get("labels", [])]
        for name in names:
            label_counts[name] = label_counts.get(name, 0) + 1
        classes = {strict_class(x) for x in names} - {None}
        if names and not classes:
            unmappable += 1
        if len(classes) == 1:
            strict_counts[classes.pop()] += 1
        elif len(classes) > 1:
            conflicts += 1
        if any(DUPLICATE.search(x) for x in names):
            dup_labelled += 1
        text = f"{i.get('title') or ''}\n{i.get('body') or ''}"
        if ISSUE_REF.search(text):
            ref_any += 1
        if DUP_REF.search(text):
            dup_phrase += 1
        if CLOSES_REF.search(text):
            closes_phrase += 1
        if names:
            lc = classify_labels([{"name": x} for x in names])
            if len(lc["excluded_other"]) == len(names):
                non_taxonomy_only += 1
        found = set(HEADING.findall(i.get("body") or ""))
        if found:
            with_heading += 1
        for h in found:
            headings[h] = headings.get(h, 0) + 1
    created = sorted(i["created_at"] for i in issues)
    return {
        "items_in_page": len(items),
        "pull_requests_in_page": len(items) - n,
        "non_pr_issues": n,
        "empty_body": empty,
        "empty_body_pct": pct(empty),
        "short_body_lt_50": short,
        "short_body_lt_50_pct": pct(short),
        "zero_labels": zero_labels,
        "zero_labels_pct": pct(zero_labels),
        "labelled_but_unmappable": unmappable,
        "labelled_but_unmappable_pct": pct(unmappable),
        "multi_class_conflicts": conflicts,
        "unique_strict_class_counts": strict_counts,
        "per_label_counts_overlapping": dict(sorted(label_counts.items(), key=lambda kv: -kv[1])),
        "duplicate_labelled": dup_labelled,
        "issue_reference_hash_number": ref_any,
        "duplicate_of_phrase": dup_phrase,
        "closes_fixes_resolves_ref": closes_phrase,
        "labels_all_non_taxonomy": non_taxonomy_only,
        "labels_all_non_taxonomy_pct": pct(non_taxonomy_only),
        "body_has_markdown_heading": with_heading,
        "body_has_markdown_heading_pct": pct(with_heading),
        "top_body_headings": dict(sorted(headings.items(), key=lambda kv: -kv[1])[:15]),
        "examples": [{"number": i["number"], "created_at": i["created_at"], "title": i.get("title"),
                      "labels": [lab["name"] for lab in i.get("labels", [])]} for i in issues[:SAMPLE_EXAMPLES]],
        "created_at_min": created[0] if created else None,
        "created_at_max": created[-1] if created else None,
        "issue_numbers": [i["number"] for i in issues],
    }


class BudgetExhausted(Exception):
    pass


class RateLimitLow(Exception):
    pass


@dataclass
class Client:
    max_calls: int
    pre_used: int = 0
    token: str | None = None
    opener: Callable[[urllib.request.Request], Any] = urllib.request.urlopen
    sleep: Callable[[float], None] = time.sleep
    used: int = 0
    log: list[dict[str, Any]] = field(default_factory=list)
    clock: Callable[[], float] = time.time
    _last_search: float = 0.0
    halt: str | None = None
    search_remaining: int | None = None
    search_reset: int | None = None
    retries: int = 0

    @property
    def total_used(self) -> int:
        return self.pre_used + self.used

    @property
    def remaining_budget(self) -> int:
        return self.max_calls - self.total_used

    def get(self, path: str, params: dict[str, Any] | None = None, search: bool = False) -> tuple[int, Any, dict[str, str]]:
        for attempt in (0, 1):
            if self.halt:
                raise RateLimitLow(self.halt)
            if self.remaining_budget < 1:
                raise BudgetExhausted
            if search:
                self._pace_search()
            status, data, headers = self._request(path, params, search)
            wait = self._retry_wait(status, headers)
            if wait is None or attempt == 1 or self.halt:
                return status, data, headers
            if wait > MAX_RATE_WAIT:
                self.halt = f"HTTP {status} rate limited; retry wait {wait:.0f}s > {MAX_RATE_WAIT:.0f}s"
                return status, data, headers
            print(f"  HTTP {status} rate limited; sleeping {wait:.0f}s then retrying once")
            self.retries += 1
            self.sleep(wait)
        raise AssertionError("unreachable")

    def _pace_search(self) -> None:
        gap = SEARCH_GAP_AUTH if self.token else SEARCH_GAP_ANON
        wait = self._last_search + gap - time.monotonic()
        if wait > 0:
            self.sleep(wait)
        if self.search_remaining is not None and self.search_remaining < SEARCH_MIN_REMAINING:
            wait = (self.search_reset or 0) - self.clock() + 1
            if wait > MAX_RATE_WAIT:
                raise RateLimitLow(f"search remaining {self.search_remaining} < {SEARCH_MIN_REMAINING}; reset in {wait:.0f}s")
            if wait > 0:
                print(f"  search remaining {self.search_remaining} < {SEARCH_MIN_REMAINING}; sleeping {wait:.0f}s to reset")
                self.sleep(wait)
            self.search_remaining = None

    def _retry_wait(self, status: int, headers: dict[str, str]) -> float | None:
        if status not in (403, 429):
            return None
        if headers.get("retry-after"):
            return float(headers["retry-after"]) + 1
        if headers.get("x-ratelimit-remaining") == "0" and headers.get("x-ratelimit-reset"):
            return max(0.0, int(headers["x-ratelimit-reset"]) - self.clock()) + 1
        return None

    def _request(self, path: str, params: dict[str, Any] | None, search: bool) -> tuple[int, Any, dict[str, str]]:
        url = API + path + ("?" + urllib.parse.urlencode(params) if params else "")
        req = urllib.request.Request(url)
        req.add_header("Accept", "application/vnd.github+json")
        req.add_header("X-GitHub-Api-Version", "2022-11-28")
        req.add_header("User-Agent", "hawkeye-git-phase0-audit")
        if self.token:
            req.add_header("Authorization", f"Bearer {self.token}")
        self.used += 1
        try:
            resp = self.opener(req)
            status, body, headers = resp.status, resp.read(), {k.lower(): v for k, v in resp.headers.items()}
        except urllib.error.HTTPError as err:
            status, body, headers = err.code, err.read(), {k.lower(): v for k, v in err.headers.items()}
        if search:
            self._last_search = time.monotonic()
        rl = {k: headers.get(k.lower()) for k in ("X-RateLimit-Resource", "X-RateLimit-Remaining", "X-RateLimit-Reset")}
        entry = {"n": self.total_used, "url": url, "status": status, **rl}
        self.log.append(entry)
        print(f"[{self.total_used}/{self.max_calls}] {status} {url}  remaining={rl['X-RateLimit-Remaining']} reset={rl['X-RateLimit-Reset']}")
        try:
            data = json.loads(body) if body else None
        except json.JSONDecodeError:
            data = None
        remaining = rl["X-RateLimit-Remaining"]
        if search:
            self.search_remaining = None if remaining is None else int(remaining)
            self.search_reset = None if rl["X-RateLimit-Reset"] is None else int(rl["X-RateLimit-Reset"])
        elif remaining is not None and int(remaining) < CORE_MIN_REMAINING and rl["X-RateLimit-Resource"] != "search":
            self.halt = f"{rl['X-RateLimit-Resource']} remaining {remaining} < {CORE_MIN_REMAINING}"
        return status, data, headers


@dataclass(order=True)
class Task:
    priority: int
    seq: int
    kind: str = field(compare=False)
    repo: str = field(compare=False)
    params: dict[str, Any] = field(compare=False, default_factory=dict)

    def describe(self) -> str:
        extra = self.params.get("cls") or self.params.get("label") or self.params.get("path") or ""
        return f"{self.kind} {self.repo} {extra}".strip()


class Audit:
    def __init__(self, client: Client, primary: str = PRIMARY, supplements: list[str] | None = None, fallbacks: list[str] | None = None):
        self.c = client
        self.primary = primary
        self.trio = [primary] + (SUPPLEMENTS if supplements is None else supplements)
        self.fallbacks = FALLBACKS if fallbacks is None else fallbacks
        self.queue: list[Task] = []
        self.seq = 0
        self.repos: dict[str, dict[str, Any]] = {}
        self.templates: dict[str, Any] = {"directory": None, "files": {}}
        self.skipped: list[dict[str, str]] = []
        self.plans: list[dict[str, Any]] = []
        self.stop_reason: str | None = None
        self.fallback: dict[str, Any] = {"triggered": None, "reason": None}
        self.preflight_info: dict[str, Any] | None = None

    def tier(self, repo: str) -> dict[str, int]:
        if repo == self.primary:
            return {"strict": 21, "label": 22, "priority_label": 22, "phrase": 23, "latest": 24}
        if repo in self.trio:
            return {"strict": 32, "label": 33, "priority_label": 33, "phrase": 34, "latest": 35}
        return {"strict": 41, "label": 45, "priority_label": 70, "phrase": 46, "latest": 44}

    def add(self, priority: int, kind: str, repo: str, **params: Any) -> None:
        self.seq += 1
        self.queue.append(Task(priority, self.seq, kind, repo, params))

    def repo(self, name: str) -> dict[str, Any]:
        return self.repos.setdefault(
            name,
            {"labels": [], "label_classes": None, "total_non_pr_issues": None, "earliest_issue": None,
             "strict_unique_per_class": {}, "per_label_counts_overlapping": {}, "duplicate_of_phrase_issues": None,
             "sample": None},
        )

    def print_plan(self, stage: str) -> None:
        pending = sorted(self.queue)
        planned = len(pending)
        fits = min(planned, self.c.remaining_budget)
        plan = {"stage": stage, "planned_calls": planned, "remaining_budget": self.c.remaining_budget,
                "calls_used_so_far": self.c.total_used, "will_not_fit": max(0, planned - self.c.remaining_budget),
                "tasks": [t.describe() for t in pending]}
        self.plans.append(plan)
        print(f"\n== PLAN ({stage}): {planned} planned calls, budget remaining {self.c.remaining_budget} "
              f"(used {self.c.total_used}/{self.c.max_calls}); {planned - fits} would not fit ==")
        for i, t in enumerate(pending):
            mark = "" if i < fits else "  [over budget]"
            print(f"  p{t.priority:<3} {t.describe()}{mark}")

    def preflight(self) -> None:
        print(f"PREFLIGHT: GITHUB_TOKEN present: {bool(self.c.token)}; hard cap {self.c.max_calls}; "
              f"pre-used {self.c.pre_used}; budget remaining {self.c.remaining_budget}")
        try:
            status, data, _ = self.c.get("/rate_limit")
        except (BudgetExhausted, RateLimitLow) as err:
            self.preflight_info = {"error": repr(err)}
            return
        res = data.get("resources", {}) if status == 200 and isinstance(data, dict) else {}
        self.preflight_info = {"status": status, **{k: {f: res.get(k, {}).get(f) for f in ("limit", "remaining", "reset")}
                                                     for k in ("core", "search")}}
        print(f"PREFLIGHT rate limits: {self.preflight_info}")

    def run(self) -> None:
        self.preflight()
        self.add(10, "labels", self.primary, page=1)
        self.add(11, "issues_sample", self.primary)
        self.add(12, "template_dir", self.primary)
        self.add(20, "repo_total", self.primary)
        self.add(self.tier(self.primary)["phrase"], "dup_phrase", self.primary)
        for r in self.trio[1:]:
            self.add(30, "labels", r, page=1)
            self.add(31, "repo_total", r)
            self.add(self.tier(r)["phrase"], "dup_phrase", r)
        if len(self.trio) > 1:
            self.add(36, "issues_sample", self.trio[1])
        self.print_plan("initial (class/label probes added after label inventory)")
        while self.queue:
            self.queue.sort()
            task = self.queue.pop(0)
            if self.c.remaining_budget < 1:
                self.queue.insert(0, task)
                self.stop_reason = self.stop_reason or "hard call cap reached"
                break
            try:
                self.execute(task)
            except RateLimitLow as err:
                self.queue.insert(0, task)
                self.stop_reason = f"rate limit floor: {err}"
                break
            except BudgetExhausted:
                self.queue.insert(0, task)
                self.stop_reason = "hard call cap reached"
                break
            self.maybe_decide_fallback()
        for t in sorted(self.queue):
            self.skipped.append({"task": t.describe(), "status": "not executed (budget)"
                                 if (self.stop_reason or "").startswith("hard") else f"not executed ({self.stop_reason})"})
        self.queue.clear()

    def execute(self, t: Task) -> None:
        getattr(self, f"do_{t.kind}")(t)

    def do_labels(self, t: Task) -> None:
        status, data, headers = self.c.get(f"/repos/{t.repo}/labels", {"per_page": 100, "page": t.params["page"]})
        r = self.repo(t.repo)
        if status != 200:
            r["labels_error"] = status
            return
        r["labels"] += [{"name": x["name"], "description": x.get("description")} for x in data]
        if 'rel="next"' in headers.get("link", ""):
            self.add(t.priority, "labels", t.repo, page=t.params["page"] + 1)
            return
        r["label_classes"] = lc = classify_labels(r["labels"])
        tier = self.tier(t.repo)
        for cls in CLASSES:
            if lc["strict"][cls]:
                self.add(tier["strict"], "strict_class", t.repo, cls=cls)
            else:
                r["strict_unique_per_class"][cls] = {"count": 0, "earliest": None, "note": "no strict label in repo; no call needed"}
        for name in [n for c in CLASSES for n in lc["strict"][c]] + lc["duplicate_like"]:
            self.add(tier["label"], "label_count", t.repo, label=name)
        for name in lc["priority_like"]:
            self.add(tier["priority_label"], "label_count", t.repo, label=name)
        self.print_plan(f"after label inventory of {t.repo}")

    def do_repo_total(self, t: Task) -> None:
        status, data, _ = self.c.get("/search/issues", {"q": f"repo:{t.repo} is:issue", "sort": "created", "order": "asc", "per_page": 1}, search=True)
        r = self.repo(t.repo)
        if status == 200:
            r["total_non_pr_issues"] = final_count(data)
            r["search_incomplete_results"] = data.get("incomplete_results")
            r["earliest_issue"] = data["items"][0]["created_at"] if data["items"] else None
        else:
            r["total_error"] = status

    def do_strict_class(self, t: Task) -> None:
        r = self.repo(t.repo)
        cls = t.params["cls"]
        q = strict_class_query(t.repo, cls, r["label_classes"]["strict"])
        if len(q) > 256:
            r["strict_unique_per_class"][cls] = {"count": None, "query": q, "note": "query exceeds 256 chars; not executed"}
            return
        status, data, _ = self.c.get("/search/issues", {"q": q, "sort": "created", "order": "asc", "per_page": 1}, search=True)
        if status == 200:
            r["strict_unique_per_class"][cls] = {"count": final_count(data), "query": q,
                                                 "earliest": data["items"][0]["created_at"] if data["items"] else None,
                                                 "incomplete_results": data.get("incomplete_results")}
            if data["items"]:
                self.add(self.tier(t.repo)["latest"], "class_latest", t.repo, cls=cls, q=q)
        else:
            r["strict_unique_per_class"][cls] = {"count": None, "query": q, "error": status,
                                                 "message": (data or {}).get("message")}

    def do_class_latest(self, t: Task) -> None:
        status, data, _ = self.c.get("/search/issues", {"q": t.params["q"], "sort": "created", "order": "desc", "per_page": 1}, search=True)
        entry = self.repo(t.repo)["strict_unique_per_class"][t.params["cls"]]
        if status == 200 and data["items"]:
            entry["latest"] = data["items"][0]["created_at"]
        elif status != 200:
            entry["latest_error"] = status

    def do_dup_phrase(self, t: Task) -> None:
        q = f'repo:{t.repo} is:issue "duplicate of"'
        status, data, _ = self.c.get("/search/issues", {"q": q, "per_page": 1}, search=True)
        self.repo(t.repo)["duplicate_of_phrase_issues"] = (
            {"count": final_count(data), "query": q, "incomplete_results": data.get("incomplete_results")}
            if status == 200 else {"count": None, "query": q, "error": status})

    def do_label_count(self, t: Task) -> None:
        q = label_query(t.repo, t.params["label"])
        status, data, _ = self.c.get("/search/issues", {"q": q, "per_page": 1}, search=True)
        self.repo(t.repo)["per_label_counts_overlapping"][t.params["label"]] = (
            final_count(data) if status == 200 else {"error": status})

    def do_issues_sample(self, t: Task) -> None:
        params = {"q": f"repo:{t.repo} is:issue", "sort": "created", "order": "desc", "per_page": 100}
        status, data, _ = self.c.get("/search/issues", params, search=True)
        self.repo(t.repo)["sample"] = (
            {"endpoint": "/search/issues", "params": params, "incomplete_results": data.get("incomplete_results"),
             **sample_quality(data["items"])} if status == 200 else {"error": status})

    def do_template_dir(self, t: Task) -> None:
        status, data, _ = self.c.get(f"/repos/{t.repo}/contents/{TEMPLATE_DIR}")
        if status != 200:
            self.templates["directory"] = {"status": status}
            return
        self.templates["directory"] = {"status": 200, "entries": [{"name": e["name"], "type": e["type"]} for e in data]}
        for e in data:
            if e["type"] == "file" and re.search(r"\.(ya?ml|md)$", e["name"], re.I):
                self.add(13, "template_file", t.repo, path=e["path"])
        self.print_plan("after template directory listing")

    def do_template_file(self, t: Task) -> None:
        status, data, _ = self.c.get(f"/repos/{t.repo}/contents/{t.params['path']}")
        name = t.params["path"].rsplit("/", 1)[-1]
        if status != 200:
            self.templates["files"][name] = {"status": status}
            return
        text = base64.b64decode(data["content"]).decode("utf-8", "replace")
        if name.lower() == "config.yml" or name.lower() == "config.yaml":
            parsed = {"format": "chooser_config",
                      "blank_issues_enabled": (m.group(1) if (m := re.search(r"blank_issues_enabled:\s*(\w+)", text)) else None),
                      "contact_links": re.findall(r"^\s*-?\s*name:\s*(.+)$", text, re.M)}
        elif name.lower().endswith((".yml", ".yaml")):
            parsed = parse_issue_form(text)
        else:
            parsed = parse_markdown_template(text)
        self.templates["files"][name] = {"status": 200, "path": t.params["path"], **parsed, "raw": text}

    def maybe_decide_fallback(self) -> None:
        if self.fallback["triggered"] is not None:
            return
        pending = [t for t in self.queue if t.repo in self.trio and t.kind in ("labels", "strict_class")]
        if pending:
            return
        combined, unknown = {}, []
        for cls in CLASSES:
            total = 0
            for r in self.trio:
                v = self.repo(r)["strict_unique_per_class"].get(cls, {}).get("count")
                if v is None:
                    unknown.append(f"{r}:{cls}")
                else:
                    total += v
            combined[cls] = total
        self.fallback["trio_unique_strict_combined"] = combined
        short = [c for c, v in combined.items() if v < FALLBACK_MIN_UNIQUE]
        if unknown and not short:
            self.fallback.update(triggered=False, reason=f"undetermined: missing counts {unknown}")
            return
        if short:
            self.fallback.update(triggered=True, reason=f"classes below {FALLBACK_MIN_UNIQUE} unique strict-mapped issues: {short}")
            for r in self.fallbacks:
                self.add(40, "labels", r, page=1)
                self.add(42, "repo_total", r)
                self.add(43, "issues_sample", r)
                self.add(self.tier(r)["phrase"], "dup_phrase", r)
            self.print_plan("fallback triggered")
        else:
            self.fallback.update(triggered=False, reason="all classes >= threshold")

    def split_sufficiency(self) -> dict[str, Any]:
        need = -(-MIN_PER_CLASS_PER_EVAL_SPLIT * 100 // round(SPLIT[2] * 100))
        out = {}
        for scope, repos in {"frappe/erpnext": [self.primary], "frappe_trio": self.trio}.items():
            per = {}
            for cls in CLASSES:
                vals = [self.repo(r)["strict_unique_per_class"].get(cls, {}).get("count") for r in repos]
                total = None if any(v is None for v in vals) else sum(vals)
                per[cls] = {"unique_strict": total,
                            "expected_val": None if total is None else int(total * SPLIT[1]),
                            "expected_test": None if total is None else int(total * SPLIT[2]),
                            "sufficient": None if total is None else total >= need}
            viable = [v["sufficient"] for v in per.values()]
            out[scope] = {"per_class": per, "split_70_15_15_viable": None if None in viable else all(viable)}
        out["rule"] = (f"70/15/15 proposed only if every class has >= {MIN_PER_CLASS_PER_EVAL_SPLIT} issues in each of "
                       f"val and test, i.e. >= {need} unique strict-mapped issues; assumes classes are spread over time, "
                       "which must be re-checked on the full chronological dump in Phase 1.")
        return out

    def cross_class_coverage(self) -> dict[str, Any]:
        need = -(-MIN_PER_CLASS_PER_EVAL_SPLIT * 100 // round(SPLIT[2] * 100))
        out: dict[str, Any] = {"threshold_unique_strict": need, "repos": {}}
        for name, r in self.repos.items():
            counts = {c: r["strict_unique_per_class"].get(c, {}).get("count") for c in CLASSES}
            out["repos"][name] = {
                "counts": counts,
                "classes_at_threshold": [c for c, v in counts.items() if v is not None and v >= need],
                "classes_unknown": [c for c, v in counts.items() if v is None],
            }
        return out

    def summary(self) -> dict[str, Any]:
        return {
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "authenticated": bool(self.c.token),
            "preflight": self.preflight_info,
            "budget": {"max_calls": self.c.max_calls, "pre_used_before_script": self.c.pre_used,
                       "script_calls": self.c.used, "total_used": self.c.total_used, "rate_limit_retries": self.c.retries,
                       "stop_reason": self.stop_reason},
            "strict_mapping_rules": {k: v.pattern for k, v in STRICT_PATTERNS.items()},
            "repos": self.repos,
            "templates": {"repo": self.primary, **self.templates},
            "fallback": self.fallback,
            "split_sufficiency": self.split_sufficiency(),
            "cross_class_coverage": self.cross_class_coverage(),
            "plans": self.plans,
            "incomplete_checks": self.skipped,
            "call_log": self.c.log,
        }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--max-calls", type=int, default=None, help="hard cap (default 35 auth / 20 unauth)")
    ap.add_argument("--pre-used", type=int, default=0, help="GitHub requests already made this session")
    ap.add_argument("--out", default="docs/audit_raw_summary.json")
    args = ap.parse_args(argv)
    token = os.environ.get("GITHUB_TOKEN") or None
    cap = args.max_calls if args.max_calls is not None else (35 if token else 20)
    if cap < 0 or args.pre_used < 0:
        ap.error("--max-calls and --pre-used must be >= 0")
    audit = Audit(Client(max_calls=cap, pre_used=args.pre_used, token=token))
    audit.run()
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(audit.summary(), indent=2) + "\n")
    print(f"\nstop reason: {audit.stop_reason}; calls {audit.c.total_used}/{cap}; "
          f"incomplete checks: {len(audit.skipped)}; wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
