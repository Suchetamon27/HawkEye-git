import ast
import hashlib
import io
import json
import urllib.error
from pathlib import Path

import pytest

from src import evidence, github_read, main

ROOT = Path(__file__).resolve().parents[3]


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def fake_github(monkeypatch, payload=None, error=None, repo_meta=None):
    repo_meta = {"private": False} if repo_meta is None else repo_meta
    calls = []

    def opener(req, timeout):
        calls.append(req)
        if error is not None:
            raise error
        if req.full_url.startswith("https://api.github.com/repos/") and "/issues/" not in req.full_url:
            return FakeResponse(json.dumps(repo_meta).encode())
        return FakeResponse(json.dumps(payload).encode())

    monkeypatch.setattr(github_read, "_urlopen", opener)
    return calls


def http_error(code, headers=None):
    return urllib.error.HTTPError("https://api.github.com/x", code, "err", headers or {}, None)


RAW_ISSUE = {"number": 42, "title": "Sales Invoice crashes on submit", "body": "Steps to reproduce: submit. Expected saved, actual Traceback ValueError: x. Version 15", "html_url": "https://github.com/frappe/erpnext/issues/42", "state": "open", "created_at": "2026-12-01T00:00:00Z", "labels": [{"name": "bug"}]}


@pytest.mark.parametrize("url", ["", "https://github.com/frappe/erpnext/pull/1", "http://github.com/a/b/issues/1", "https://github.com/a/b/issues/0", "https://evil.com/a/b/issues/1", "https://github.com/a/b/c/issues/1"])
def test_issue_url_validation_rejects_bad_urls(client, monkeypatch, url):
    calls = fake_github(monkeypatch, RAW_ISSUE)
    r = client.get("/github/issue", params={"url": url})
    assert r.status_code == 422 and calls == []


def test_issue_fetch_returns_clean_fields_and_never_labels(client, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "secret-test-token")
    calls = fake_github(monkeypatch, RAW_ISSUE)
    r = client.get("/github/issue", params={"url": "https://github.com/Frappe/ERPNext/issues/42"})
    assert r.status_code == 200
    j = r.json()
    assert j == {"repo": "frappe/erpnext", "number": 42, "title": RAW_ISSUE["title"], "body": RAW_ISSUE["body"], "body_truncated": False, "html_url": RAW_ISSUE["html_url"], "state": "open", "created_at": RAW_ISSUE["created_at"]}
    assert [c.get_method() for c in calls] == ["GET", "GET"]
    assert [c.full_url for c in calls] == ["https://api.github.com/repos/frappe/erpnext/issues/42", "https://api.github.com/repos/frappe/erpnext"]


def test_pull_request_url_is_rejected(client, monkeypatch):
    fake_github(monkeypatch, RAW_ISSUE | {"pull_request": {"url": "x"}})
    r = client.get("/github/issue", params={"url": "https://github.com/frappe/erpnext/issues/42"})
    assert r.status_code == 422 and "pull request" in r.json()["detail"]


@pytest.mark.parametrize(
    "error,status",
    [
        (http_error(404), 404),
        (http_error(403, {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "0"}), 429),
        (http_error(429, {"Retry-After": "30"}), 429),
        (http_error(403), 403),
        (http_error(401), 502),
        (urllib.error.URLError("offline"), 502),
    ],
)
def test_github_errors_are_mapped(client, monkeypatch, error, status):
    fake_github(monkeypatch, error=error)
    r = client.get("/github/issue", params={"url": "https://github.com/frappe/erpnext/issues/42"})
    assert r.status_code == status
    if status == 429:
        assert "rate limit" in r.json()["detail"] and "retry-after" in r.headers


def test_token_is_sent_only_as_server_side_header(client, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "secret-test-token")
    calls = fake_github(monkeypatch, RAW_ISSUE)
    j = client.get("/github/issue", params={"url": "https://github.com/frappe/erpnext/issues/42"}).json()
    assert calls[0].get_header("Authorization") == "Bearer secret-test-token"
    assert "secret-test-token" not in json.dumps(j)


def test_anonymous_when_token_unset(client, monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    calls = fake_github(monkeypatch, RAW_ISSUE)
    assert client.get("/github/issue", params={"url": "https://github.com/frappe/erpnext/issues/42"}).status_code == 200
    assert calls[0].get_header("Authorization") is None
    assert len(calls) == 1  # anonymous requests cannot see private repos, so no visibility check


def test_repo_issues_uses_one_capped_search_call_and_drops_prs(client, monkeypatch):
    items = [RAW_ISSUE | {"number": n} for n in range(1, 31)] + [RAW_ISSUE | {"number": 99, "pull_request": {}}]
    calls = fake_github(monkeypatch, {"total_count": 31, "incomplete_results": False, "items": items})
    r = client.get("/github/repo-issues", params={"repo": "frappe/erpnext", "limit": 30, "triage": True})
    assert r.status_code == 200
    j = r.json()
    assert len(calls) == 1
    q = calls[0].full_url
    assert "per_page=30" in q and "is%3Aissue" in q and "is%3Aopen" in q and "is%3Apublic" in q and "sort=created" in q
    assert len(j["items"]) == 30 and 99 not in [i["issue"]["number"] for i in j["items"]]
    t = j["items"][0]["triage"]
    assert t["classification"]["candidate_category"] in {"Bug", "Feature Request", "Documentation", "Question/Support"}


@pytest.mark.parametrize("params", [{"repo": "not-a-repo"}, {"repo": "a/b", "limit": 31}, {"repo": "a/b", "limit": 0}])
def test_repo_issues_rejects_bad_input(client, monkeypatch, params):
    calls = fake_github(monkeypatch, {"items": []})
    assert client.get("/github/repo-issues", params=params).status_code == 422
    assert calls == []


def test_repo_issues_unknown_repo_is_404(client, monkeypatch):
    fake_github(monkeypatch, error=http_error(422))
    assert client.get("/github/repo-issues", params={"repo": "nobody/nothing"}).status_code == 404


def test_demo_snapshot_is_real_committed_data_and_triaged_by_model(client):
    snap = json.loads((ROOT / "data/sample/erpnext_open_issues_v1.json").read_text())
    r = client.get("/demo/issues", params={"limit": 5, "triage": True})
    assert r.status_code == 200
    j = r.json()
    assert j["total"] == len(snap["issues"]) == 30 and len(j["items"]) == 5
    assert [i["issue"]["number"] for i in j["items"]] == [i["number"] for i in snap["issues"][:5]]
    assert all("labels" not in i for i in snap["issues"])
    direct = client.post("/triage", json={"title": snap["issues"][0]["title"], "body": snap["issues"][0]["body"], "repo": "frappe/erpnext", "issue_number": snap["issues"][0]["number"]}).json()
    assert j["items"][0]["triage"] == direct
    page2 = client.get("/demo/issues", params={"limit": 5, "offset": 5}).json()
    assert page2["items"][0]["issue"]["number"] == snap["issues"][5]["number"] and page2["items"][0]["triage"] is None


def test_model_metrics_come_from_committed_files(client):
    j = client.get("/model/metrics").json()
    base = json.loads((ROOT / "docs/phase1/baseline_metrics.json").read_text())
    svc = base["models"]["calibrated_linear_svc"]
    assert j["test"]["confusion_matrix"] == svc["test"]["confusion_matrix"]
    assert j["test"]["per_class"] == svc["test"]["per_class"]
    by_id = {m["id"]: m for m in j["comparison"]}
    assert by_id["calibrated_linear_svc"]["macro_f1"] == svc["test"]["macro_f1"] == 0.6127
    assert by_id["logistic_regression"]["macro_f1"] == base["models"]["logistic_regression"]["test"]["macro_f1"]
    assert j["transfer"]["frappe_documentation"]["recall_Documentation"] == 0.1404
    assert j["transfer"]["frappe_question_support_ablation"]["n"] == 141
    assert j["abstention"]["val"]["threshold"] == 0.6
    assert j["duplicates"]["metrics"] is None
    for src in j["sources"]:
        assert hashlib.sha256((ROOT / src["path"]).read_bytes()).hexdigest() == src["sha256"]


def test_frozen_artifacts_are_unchanged():
    meta = json.loads((ROOT / "artifacts/triage_model_v1.json").read_text())
    assert meta["artifact"]["sha256"] == "4647fcd35bb36a5966f1017af06f21a331ff2a1c169513f94e19ca89cc56b638"
    assert hashlib.sha256((ROOT / meta["artifact"]["path"]).read_bytes()).hexdigest() == meta["artifact"]["sha256"]
    assert meta["training_data"]["dataset_sha256"] == "e5f8f219aa650b60bf28f230fac4a84ac6fd41986d28a9ee45f5709a5c6a67ca"
    assert hashlib.sha256((ROOT / "ml/data/snapshots/v1/manifest.json").read_bytes()).hexdigest() == meta["training_data"]["manifest_sha256"]


def test_completeness_checks_list_present_missing_and_not_applicable(client):
    body = {"title": "Sales Invoice crashes", "body": "When I submit the sales invoice the page crashes and nothing is saved at all for me", "repo": "frappe/erpnext"}
    m = client.post("/triage", json=body).json()["missing_information"]
    status = {c["field"]: c["status"] for c in m["checks"]}
    assert m["category_checked"] == "Bug"
    assert status["description"] == "present" and status["steps_to_reproduce"] == "missing"
    assert status["problem_or_use_case"] == status["documentation_location"] == "not_applicable"
    assert {x["field"] for x in m["missing"]} <= set(status) | {"unanswered_template_sections"}
    assert {c["field"] for c in m["checks"] if c["status"] == "missing"} == {x["field"] for x in m["missing"]} - {"unanswered_template_sections"}


def test_cors_origins_from_env():
    assert main.cors_origins(None) == main.DEFAULT_CORS_ORIGINS
    assert main.cors_origins(" https://a.vercel.app/ ,https://b.dev ") == ["https://a.vercel.app", "https://b.dev"]
    assert main.cors_origins(" , ") == main.DEFAULT_CORS_ORIGINS


def test_cors_preflight_allows_default_vite_origin(client):
    r = client.options("/triage", headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "POST"})
    assert r.headers.get("access-control-allow-origin") == "http://localhost:5173"


def test_startup_loads_model_once(monkeypatch):
    from fastapi.testclient import TestClient

    main._load_model.cache_clear()
    with TestClient(main.app) as c:
        assert main._load_model.cache_info().currsize == 1
        c.get("/health")
        c.post("/triage", json={"title": "Crash on submit", "repo": "frappe/erpnext"})
        assert main._load_model.cache_info().misses == 1


def test_github_read_client_only_issues_get_requests():
    tree = ast.parse(Path(github_read.__file__).read_text())
    methods = {kw.value.value for n in ast.walk(tree) if isinstance(n, ast.Call) for kw in n.keywords if kw.arg == "method" and isinstance(kw.value, ast.Constant)}
    assert methods == {"GET"}
    # The read-only client never imports the App/auth/executor layer.
    names = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    names |= {(n.module or "").split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert not names & {"jwt", "sqlalchemy", "automation", "persistence"}
    # GitHub writes exist only behind the approval executor and the signed webhook.
    posts = sorted(r.path for r in main.app.routes if "POST" in getattr(r, "methods", set()))
    assert posts == [
        "/approvals/{proposal_id}/approve",
        "/approvals/{proposal_id}/execute",
        "/approvals/{proposal_id}/feedback",
        "/approvals/{proposal_id}/reject",
        "/approvals/{proposal_id}/revoke",
        "/auth/login",
        "/auth/logout",
        "/triage",
        "/webhooks/github",
    ]


def test_startup_survives_a_corrupt_duplicate_index(monkeypatch):
    from fastapi.testclient import TestClient

    def broken():
        raise EOFError("truncated index")

    monkeypatch.setattr(main, "get_duplicate_index", broken)
    with TestClient(main.app) as c:
        assert c.get("/health").status_code == 200


def test_private_repository_issue_is_not_returned(client, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "secret-test-token")
    fake_github(monkeypatch, RAW_ISSUE, repo_meta={"private": True})
    r = client.get("/github/issue", params={"url": "https://github.com/frappe/erpnext/issues/42"})
    assert r.status_code == 404 and RAW_ISSUE["title"] not in r.text


def test_transferred_issue_reports_its_current_repository(client, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "secret-test-token")
    calls = fake_github(monkeypatch, RAW_ISSUE | {"repository_url": "https://api.github.com/repos/Frappe/Helpdesk"})
    j = client.get("/github/issue", params={"url": "https://github.com/frappe/erpnext/issues/42"}).json()
    assert j["repo"] == "frappe/helpdesk"
    assert calls[1].full_url == "https://api.github.com/repos/frappe/helpdesk"
