"""Phase 1 snapshot fetch for HawkEye-git (read-only GitHub Search, stdlib only).

Fetches issues for the owner-approved corpus with the strict label mapping
recorded in ``docs/audit_raw_summary.json``, inside the approved creation-date
window, plus duplicate-reference evidence. Every request goes through
``audit_repos.Client`` (hard call cap, Search pacing, Retry-After handling).

Classes with more than ``CAP`` audited issues are fetched in ``SLICES`` equal
creation-date slices (first page of each slice), so the capped sample spans the
whole window instead of only the most recent issues. The sum of the slice
``total_count`` values is the exact in-window count.

Issue text is written under ``ml/data/raw/`` (gitignored). The call log and
query counts are written to ``docs/phase1/fetch_log.json``.

Usage:
    python ml/data/fetch_snapshot.py --max-calls 150
"""

from __future__ import annotations

import argparse
import gzip
import json
import os
import sys
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from audit_repos import (  # noqa: E402
    BudgetExhausted,
    Client,
    RateLimitLow,
    label_query,
    strict_class_query,
)

ROOT = Path(__file__).resolve().parents[2]
AUDIT_JSON = ROOT / "docs" / "audit_raw_summary.json"
RAW_DIR = ROOT / "ml" / "data" / "raw" / "snapshot_v1"
LOG_JSON = ROOT / "docs" / "phase1" / "fetch_log.json"

CORPUS = ["frappe/erpnext", "frappe/frappe", "frappe/helpdesk", "scikit-learn/scikit-learn"]
WINDOW = ("2015-07-01", "2026-12-14")
CAP = 1000
SLICES = 10
PER_PAGE = 100
SEARCH_MAX_RESULTS = 1000

ISSUE_FIELDS = ("id", "number", "html_url", "title", "body", "created_at", "updated_at", "author_association", "comments")


def date_slices(start: str, end: str, n: int) -> list[tuple[str, str]]:
    a, b = date.fromisoformat(start), date.fromisoformat(end)
    days = (b - a).days + 1
    edges = [a + timedelta(days=round(i * days / n)) for i in range(n + 1)]
    return [(edges[i].isoformat(), (edges[i + 1] - timedelta(days=1)).isoformat()) for i in range(n)]


def slim(item: dict[str, Any]) -> dict[str, Any]:
    out = {k: item.get(k) for k in ISSUE_FIELDS}
    out["labels"] = [lab["name"] for lab in item.get("labels", [])]
    user = item.get("user") or {}
    out["user_login"] = user.get("login")
    out["user_type"] = user.get("type")
    return out


@dataclass
class Query:
    qid: str
    kind: str  # class | dup_phrase | dup_label
    repo: str
    q: str
    cls: str | None = None
    slice: tuple[str, str] | None = None
    max_pages: int = 1
    pages_done: int = 0
    total_count: int | None = None
    incomplete: bool = False
    errors: list[int] = field(default_factory=list)
    items: list[dict[str, Any]] = field(default_factory=list)

    def more_pages(self) -> bool:
        if self.total_count is None:
            return self.pages_done == 0
        avail = min(self.total_count, SEARCH_MAX_RESULTS)
        return self.pages_done < self.max_pages and self.pages_done * PER_PAGE < avail


def plan_queries(audit: dict[str, Any]) -> list[Query]:
    queries: list[Query] = []
    lo, hi = WINDOW
    for repo in CORPUS:
        r = audit["repos"][repo]
        strict = r["label_classes"]["strict"]
        for cls, info in r["strict_unique_per_class"].items():
            if not strict.get(cls) or not info.get("count"):
                continue
            base = strict_class_query(repo, cls, strict)
            if info["count"] > CAP:
                for i, (a, b) in enumerate(date_slices(lo, hi, SLICES)):
                    queries.append(Query(f"{repo}|{cls}|s{i}", "class", repo, f"{base} created:{a}..{b}", cls, (a, b), max_pages=1))
            else:
                pages = -(-info["count"] // PER_PAGE)
                queries.append(Query(f"{repo}|{cls}|all", "class", repo, f"{base} created:{lo}..{hi}", cls, (lo, hi), max_pages=pages))
        queries.append(Query(f"{repo}|dup_phrase", "dup_phrase", repo, f'repo:{repo} is:issue "duplicate of"', max_pages=10))
        for name in r["label_classes"].get("duplicate_like", []):
            queries.append(Query(f"{repo}|dup_label|{name}", "dup_label", repo, label_query(repo, name), max_pages=10))
    return queries


class Fetcher:
    def __init__(self, client: Client, queries: list[Query]):
        self.c = client
        self.queries = queries
        self.comments: dict[str, list[dict[str, Any]]] = {}
        self.stop_reason: str | None = None
        self.skipped: list[str] = []

    def page(self, q: Query) -> None:
        params = {"q": q.q, "sort": "created", "order": "desc", "per_page": PER_PAGE, "page": q.pages_done + 1}
        status, data, _ = self.c.get("/search/issues", params, search=True)
        q.pages_done += 1
        if status != 200 or not isinstance(data, dict):
            q.errors.append(status)
            q.max_pages = q.pages_done
            return
        q.total_count = data.get("total_count")
        q.incomplete = q.incomplete or bool(data.get("incomplete_results"))
        q.items.extend(slim(it) for it in data.get("items", []) if "pull_request" not in it)

    def run_stage(self, name: str, queries: list[Query], until_done: bool) -> None:
        print(f"STAGE {name}: {len(queries)} queries; budget remaining {self.c.remaining_budget}")
        for q in queries:
            while q.more_pages() and (until_done or q.pages_done == 0):
                if self.stop_reason:
                    return
                try:
                    self.page(q)
                except (BudgetExhausted, RateLimitLow) as err:
                    self.stop_reason = f"{type(err).__name__}: {err}" if str(err) else "hard call cap reached"
                    return

    def run_comments(self, issues: list[tuple[str, int]]) -> None:
        print(f"STAGE comments: {len(issues)} issues; budget remaining {self.c.remaining_budget}")
        for repo, number in issues:
            if self.stop_reason:
                self.skipped.append(f"comments {repo}#{number}")
                continue
            try:
                status, data, _ = self.c.get(f"/repos/{repo}/issues/{number}/comments", {"per_page": 100})
            except (BudgetExhausted, RateLimitLow) as err:
                self.stop_reason = f"{type(err).__name__}: {err}" if str(err) else "hard call cap reached"
                self.skipped.append(f"comments {repo}#{number}")
                continue
            key = f"{repo}#{number}"
            self.comments[key] = (
                [{"id": c.get("id"), "created_at": c.get("created_at"), "user_login": (c.get("user") or {}).get("login"), "body": c.get("body")} for c in data]
                if status == 200 and isinstance(data, list)
                else [{"error": status}]
            )

    def run(self) -> None:
        cls_q = [q for q in self.queries if q.kind == "class"]
        dup_q = [q for q in self.queries if q.kind != "class"]
        self.run_stage("class first pages (exact in-window counts)", cls_q, until_done=False)
        self.run_stage("class remaining pages (uncapped classes)", [q for q in cls_q if q.slice == WINDOW], until_done=True)
        self.run_stage("duplicate evidence", dup_q, until_done=True)
        labelled = sorted({(q.repo, it["number"]) for q in dup_q if q.kind == "dup_label" for it in q.items})
        self.run_comments(labelled)
        self.run_top_ups(cls_q)
        for q in self.queries:
            if q.more_pages():
                self.skipped.append(f"{q.qid} page {q.pages_done + 1}+")

    def run_top_ups(self, cls_q: list[Query]) -> None:
        order = self.top_up_order(cls_q)
        print(f"STAGE slice top-up pages: {len(order)} candidates; budget remaining {self.c.remaining_budget}")
        for q in order:
            if sum(len(o.items) for o in cls_q if (o.repo, o.cls) == (q.repo, q.cls)) >= CAP:
                q.max_pages = q.pages_done
                continue
            self.run_stage(f"top-up {q.qid}", [q], until_done=True)
            if self.stop_reason:
                return

    @staticmethod
    def top_up_order(cls_q: list[Query]) -> list[Query]:
        """Second pages for sliced classes still short of CAP, largest shortfall first."""
        fetched: dict[tuple[str, str | None], int] = {}
        for q in cls_q:
            fetched[(q.repo, q.cls)] = fetched.get((q.repo, q.cls), 0) + len(q.items)
        out = []
        for q in cls_q:
            if q.slice != WINDOW and fetched[(q.repo, q.cls)] < CAP:
                q.max_pages = 2
                if q.more_pages():
                    out.append(q)
        return sorted(out, key=lambda q: fetched[(q.repo, q.cls)])

    def write(self) -> dict[str, Any]:
        RAW_DIR.mkdir(parents=True, exist_ok=True)
        with gzip.open(RAW_DIR / "issues.jsonl.gz", "wt", encoding="utf-8") as fh:
            for q in self.queries:
                for it in q.items:
                    fh.write(json.dumps({"query_id": q.qid, "kind": q.kind, "repo": q.repo, "class": q.cls, **it}) + "\n")
        with gzip.open(RAW_DIR / "comments.jsonl.gz", "wt", encoding="utf-8") as fh:
            for key, comments in self.comments.items():
                fh.write(json.dumps({"issue": key, "comments": comments}) + "\n")
        log = {
            "window": WINDOW,
            "cap_per_repo_class": CAP,
            "slices": SLICES,
            "budget": {
                "max_calls": self.c.max_calls,
                "calls_used": self.c.total_used,
                "rate_limit_retries": self.c.retries,
                "stop_reason": self.stop_reason or "all planned pages fetched",
            },
            "queries": [
                {
                    "qid": q.qid, "kind": q.kind, "repo": q.repo, "class": q.cls, "q": q.q, "slice": q.slice,
                    "total_count": q.total_count, "incomplete_results": q.incomplete, "pages_fetched": q.pages_done,
                    "items_fetched": len(q.items), "errors": q.errors,
                }
                for q in self.queries
            ],
            "comments_fetched_for": sorted(self.comments),
            "skipped": self.skipped,
            "call_log": self.c.log,
        }
        LOG_JSON.parent.mkdir(parents=True, exist_ok=True)
        LOG_JSON.write_text(json.dumps(log, indent=1) + "\n")
        return log


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--max-calls", type=int, default=150)
    ap.add_argument("--overwrite", action="store_true", help="replace an existing raw snapshot")
    args = ap.parse_args(argv)
    if args.max_calls < 0:
        ap.error("--max-calls must be >= 0")
    if (RAW_DIR / "issues.jsonl.gz").exists() and not args.overwrite:
        ap.error(f"{RAW_DIR} already holds a snapshot; bump the version or pass --overwrite")
    token = os.environ.get("GITHUB_TOKEN") or None
    queries = plan_queries(json.loads(AUDIT_JSON.read_text()))
    first = sum(1 for q in queries if q.kind == "class")
    print(f"PREFLIGHT: GITHUB_TOKEN present: {bool(token)}; hard cap {args.max_calls}; planned class queries {first} "
          f"(min calls {first}, planned max {sum(q.max_pages for q in queries)} before top-ups and comments)")
    client = Client(max_calls=args.max_calls, token=token)
    try:
        status, data, _ = client.get("/rate_limit")
        res = data.get("resources", {}) if status == 200 and isinstance(data, dict) else {}
        print("PREFLIGHT rate limits:", {k: {f: res.get(k, {}).get(f) for f in ("limit", "remaining")} for k in ("core", "search")})
    except (BudgetExhausted, RateLimitLow) as err:
        print("PREFLIGHT failed:", repr(err))
        return 1
    f = Fetcher(client, queries)
    f.run()
    log = f.write()
    print(f"stop reason: {log['budget']['stop_reason']}; calls {client.total_used}/{args.max_calls}; skipped {len(f.skipped)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
