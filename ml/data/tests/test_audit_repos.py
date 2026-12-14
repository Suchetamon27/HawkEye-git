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
        return FakeResp({"total_count": 7, "incomplete_results": False, "items": [{"created_at": "2020-01-01T00:00:00Z"}]})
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
