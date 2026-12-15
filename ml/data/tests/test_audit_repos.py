import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import audit_repos as a  # noqa: E402


def test_strict_mapping_is_anchored():
    assert a.strict_class("bug") == "Bug"
    assert a.strict_class("Type: Bug") == "Bug"
    assert a.strict_class("kind/feature") == "Feature Request"
    assert a.strict_class("enhancement") == "Feature Request"
    assert a.strict_class("documentation") == "Documentation"
    assert a.strict_class("question") == "Question/Support"
    assert a.strict_class("bug: upstream") is None
    assert a.strict_class("help wanted") is None
    assert a.strict_class("accounts") is None


def test_classify_and_strict_query_excludes_other_classes():
    lc = a.classify_labels([{"name": n} for n in ["bug", "feature-request", "docs", "priority: high", "duplicate", "stock", "needs docs review"]])
    assert lc["strict"]["Bug"] == ["bug"]
    assert lc["priority_like"] == ["priority: high"]
    assert lc["duplicate_like"] == ["duplicate"]
    assert lc["ambiguous_taxonomy_like"] == ["needs docs review"]
    q = a.strict_class_query("o/r", "Bug", lc["strict"])
    assert q == 'repo:o/r is:issue label:"bug" -label:"feature-request" -label:"docs"'


def test_issue_form_fields_and_required_flags():
    text = """name: Bug report
description: Report a bug
labels: ["bug"]
body:
  - type: markdown
    attributes:
      value: Thanks
  - type: textarea
    id: steps
    attributes:
      label: Steps to reproduce
    validations:
      required: true
  - type: input
    id: version
    attributes:
      label: Version
"""
    parsed = a.parse_issue_form(text)
    assert parsed["auto_labels"] == ["bug"]
    fields = [f for f in parsed["fields"] if f["type"] != "markdown"]
    assert fields == [
        {"type": "textarea", "id": "steps", "label": "Steps to reproduce", "required": True},
        {"type": "input", "id": "version", "label": "Version", "required": False},
    ]


def test_markdown_template_headings():
    parsed = a.parse_markdown_template("---\nname: Feature\nlabels: feature-request\n---\n## Is your feature request related?\n**Describe the solution**\n")
    assert parsed["front_matter"]["labels"] == "feature-request"
    assert parsed["headings"] == ["Is your feature request related?"]
    assert parsed["bold_prompts"] == ["Describe the solution"]


def test_sample_quality_excludes_prs_and_counts_unique_classes():
    items = [
        {"number": 1, "title": "x", "body": "", "labels": [{"name": "bug"}], "created_at": "2026-01-02T00:00:00Z"},
        {"number": 2, "title": "dup of #1", "body": "Duplicate of #1" + "x" * 60, "labels": [{"name": "bug"}, {"name": "enhancement"}], "created_at": "2026-01-01T00:00:00Z"},
        {"number": 3, "title": "pr", "body": "", "labels": [], "created_at": "2026-01-03T00:00:00Z", "pull_request": {}},
        {"number": 4, "title": "y", "body": None, "labels": [{"name": "stock"}], "created_at": "2026-01-04T00:00:00Z"},
    ]
    s = a.sample_quality(items)
    assert (s["non_pr_issues"], s["pull_requests_in_page"]) == (3, 1)
    assert s["unique_strict_class_counts"]["Bug"] == 1
    assert s["multi_class_conflicts"] == 1
    assert s["labelled_but_unmappable"] == 1
    assert s["per_label_counts_overlapping"]["bug"] == 2
    assert s["duplicate_of_phrase"] == 1
    assert s["created_at_min"] == "2026-01-01T00:00:00Z"


class FakeResp:
    def __init__(self, data, link=""):
        self.status = 200
        self._body = json.dumps(data).encode()
        self.headers = {"X-RateLimit-Remaining": "4000", "X-RateLimit-Reset": "0", "X-RateLimit-Resource": "core", "Link": link}

    def read(self):
        return self._body


def fake_opener(req):
    url = req.full_url
    if "/labels" in url:
        return FakeResp([{"name": "bug"}, {"name": "enhancement"}, {"name": "documentation"}, {"name": "question"}])
    if "/search/issues" in url:
        return FakeResp({"total_count": 7, "incomplete_results": False, "items": [{"number": 1, "title": "t", "created_at": "2020-01-01T00:00:00Z"}]})
    if "/issues" in url:
        return FakeResp([])
    if url.endswith("ISSUE_TEMPLATE"):
        return FakeResp([{"name": "bug.yml", "type": "file", "path": ".github/ISSUE_TEMPLATE/bug.yml"}])
    return FakeResp({"content": "bmFtZTogQnVn"})


def test_budget_never_exceeded_and_skips_reported():
    client = a.Client(max_calls=12, pre_used=2, token="t", opener=fake_opener, sleep=lambda s: None)
    audit = a.Audit(client)
    audit.run()
    summary = audit.summary()
    assert client.total_used == 12
    assert summary["budget"]["stop_reason"] == "hard call cap reached"
    assert summary["incomplete_checks"]
    assert all(s["status"] == "not executed (budget)" for s in summary["incomplete_checks"])
    assert summary["plans"][0]["planned_calls"] > 0


def test_split_threshold_is_200_for_30_per_eval_split():
    audit = a.Audit(a.Client(max_calls=0), supplements=[])
    for cls, n in zip(a.CLASSES, [200, 200, 199, 200]):
        audit.repo(a.PRIMARY)["strict_unique_per_class"][cls] = {"count": n}
    per = audit.split_sufficiency()["frappe/erpnext"]["per_class"]
    assert per["Bug"]["sufficient"] is True
    assert per["Documentation"]["sufficient"] is False


def test_lowercase_headers_paginate_and_floor_keeps_result():
    pages = []

    def opener(req):
        if "/rate_limit" in req.full_url:
            return FakeResp({"resources": {"core": {"limit": 5000, "remaining": 4000, "reset": 0}}})
        resp = FakeResp([{"name": f"l{len(pages)}"}], link='<x>; rel="next"' if not pages else "")
        resp.headers = {k.lower(): v for k, v in resp.headers.items()}
        resp.headers["x-ratelimit-remaining"] = "5" if pages else "4000"
        pages.append(req.full_url)
        return resp

    audit = a.Audit(a.Client(max_calls=10, token="t", opener=opener, sleep=lambda s: None), supplements=[], fallbacks=[])
    audit.run()
    assert len(pages) == 2
    assert [x["name"] for x in audit.repo(a.PRIMARY)["labels"]] == ["l0", "l1"]
    assert audit.stop_reason.startswith("rate limit floor")
    assert audit.skipped


def test_incomplete_search_count_is_unknown():
    assert a.final_count({"total_count": 5, "incomplete_results": True}) is None
    assert a.final_count({"total_count": 5, "incomplete_results": False}) == 5


def test_max_calls_zero_makes_no_requests(tmp_path, monkeypatch):
    monkeypatch.setattr(a.urllib.request, "urlopen", lambda req: (_ for _ in ()).throw(AssertionError("called")))
    assert a.main(["--max-calls", "0", "--out", str(tmp_path / "s.json")]) == 0


def test_preflight_and_sample_use_search_is_issue():
    urls = []

    def opener(req):
        urls.append(req.full_url)
        if "/rate_limit" in req.full_url:
            return FakeResp({"resources": {"core": {"limit": 5000, "remaining": 4999, "reset": 1},
                                           "search": {"limit": 30, "remaining": 30, "reset": 1}}})
        if "/search/issues" in req.full_url and "per_page=100" in req.full_url:
            return FakeResp({"total_count": 1, "incomplete_results": False, "items": [
                {"number": 5, "created_at": "2024-01-01T00:00:00Z", "title": "Crash", "body": "### Steps\ncloses #4",
                 "labels": [{"name": "accounts"}]}]})
        return fake_opener(req)

    audit = a.Audit(a.Client(max_calls=3, token="t", opener=opener, sleep=lambda s: None), supplements=[], fallbacks=[])
    audit.run()
    assert "/rate_limit" in urls[0]
    assert audit.preflight_info["search"]["remaining"] == 30
    sample = audit.repo(a.PRIMARY)["sample"]
    assert sample["params"]["q"] == "repo:frappe/erpnext is:issue"
    assert sample["params"]["order"] == "desc" and sample["params"]["per_page"] == 100
    assert sample["examples"][0]["title"] == "Crash"
    assert sample["body_has_markdown_heading"] == 1
    assert sample["closes_fixes_resolves_ref"] == 1
    assert sample["labels_all_non_taxonomy"] == 1


class RateLimited(FakeResp):
    def __init__(self, headers):
        super().__init__({"message": "secondary rate limit"})
        self.status = 403
        self.headers = headers


def test_retry_after_is_honoured_once():
    slept, calls = [], []

    def opener(req):
        calls.append(1)
        if len(calls) == 1:
            return RateLimited({"Retry-After": "7"})
        return FakeResp({"total_count": 3, "incomplete_results": False, "items": []})

    client = a.Client(max_calls=5, token="t", opener=opener, sleep=slept.append)
    status, data, _ = client.get("/search/issues", {"q": "x"}, search=True)
    assert status == 200 and data["total_count"] == 3
    assert 8.0 in slept and client.retries == 1 and client.used == 2


def test_search_waits_for_reset_when_remaining_below_floor():
    slept = []
    client = a.Client(max_calls=5, token="t", opener=fake_opener, sleep=slept.append, clock=lambda: 100.0)
    client.search_remaining, client.search_reset = a.SEARCH_MIN_REMAINING - 1, 130
    client.get("/search/issues", {"q": "x"}, search=True)
    assert 31.0 in slept
    client.search_remaining, client.search_reset = 0, 100 + 10_000
    import pytest
    with pytest.raises(a.RateLimitLow):
        client.get("/search/issues", {"q": "x"}, search=True)


def test_fallback_probes_all_four_classes():
    audit = a.Audit(a.Client(max_calls=0), supplements=[], fallbacks=["x/y"])
    audit.repos["x/y"] = audit.repo("x/y")
    audit.c.get = lambda *args, **kw: (200, [{"name": "bug"}, {"name": "enhancement"}, {"name": "docs"}, {"name": "question"}], {})
    audit.do_labels(a.Task(40, 1, "labels", "x/y", {"page": 1}))
    queued = {t.params.get("cls") for t in audit.queue if t.kind == "strict_class"}
    assert queued == set(a.CLASSES)


def test_duplicate_like_excludes_method_labels():
    lc = a.classify_labels([{"name": n} for n in ["Duplicate Report", "status: duplicate", "dupe", "duplicated"]])
    assert lc["duplicate_like"] == ["Duplicate Report", "status: duplicate", "dupe"]


def test_core_rate_limit_below_floor_stops_without_sleeping():
    slept = []
    headers = {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "0", "X-RateLimit-Resource": "core", "Retry-After": "7"}
    client = a.Client(max_calls=5, token="t", opener=lambda req: RateLimited(headers), sleep=slept.append)
    status, _, _ = client.get("/repos/o/r/labels")
    assert status == 403 and client.halt and client.used == 1 and slept == []
