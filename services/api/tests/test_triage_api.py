import ast
from pathlib import Path

import pytest

from src import main
from src.triage.duplicates import DuplicateIndex, build_index
from src.triage.model import ArtifactError

BUG = {
    "title": "Sales Invoice crashes with 500 Internal Server Error after upgrade",
    "body": "### Steps to reproduce\n1. Open Sales Invoice\n2. Submit\n\nExpected: saved. Actual: error\n\n```\nTraceback (most recent call last):\nValidationError: Wrong total\n```\nVersion: v15.2.0",
    "repo": "frappe/erpnext",
}
QUESTION = {"title": "How do I configure email accounts?", "body": "Hi, how can I set up email? Thanks", "repo": "frappe/erpnext"}
FRAPPE_DOC = {"title": "Docs missing for workspace setup", "body": "The documentation page doesn't explain workspace setup", "repo": "frappe/frappe"}


def test_triage_bug_is_auto_triaged_with_full_response(client):
    r = client.post("/triage", json=BUG)
    assert r.status_code == 200
    j = r.json()
    c = j["classification"]
    assert j["model_version"] == "triage-v1"
    assert c["candidate_category"] == "Bug" and c["category"] == "Bug"
    assert c["review_status"] == "auto_triaged" and c["review_reasons"] == []
    assert c["confidence"] >= c["threshold"] == 0.6
    assert set(c["probabilities"]) == {"Bug", "Documentation", "Feature Request", "Question/Support"}
    assert sum(c["probabilities"].values()) == pytest.approx(1, abs=1e-3)
    assert c["confidence"] == max(c["probabilities"].values())
    assert c["explanation"]["top_terms"] and all(t["weight"] > 0 for t in c["explanation"]["top_terms"])
    assert "Bug" in c["explanation"]["summary"]
    assert j["urgency"]["level"] == "critical"
    assert j["missing_information"]["complete"] is True
    assert j["duplicates"]["status"] == "index_unavailable"


def test_explanation_terms_occur_in_input(client):
    c = client.post("/triage", json=BUG).json()["classification"]
    text = (BUG["title"] + " " + BUG["body"]).lower()
    for t in c["explanation"]["top_terms"]:
        assert all(w in text for w in t["term"].split())


def test_question_support_is_never_auto_assigned(client):
    c = client.post("/triage", json=QUESTION).json()["classification"]
    assert c["candidate_category"] == "Question/Support"
    assert c["category"] is None
    assert c["review_status"] == "needs_human_review"
    assert "question_support_abstention" in c["review_reasons"]
    assert "0/141" in c["explanation"]["summary"]


def test_frappe_documentation_carries_domain_shift_warning(client):
    c = client.post("/triage", json=FRAPPE_DOC).json()["classification"]
    assert c["candidate_category"] == "Documentation"
    assert "documentation_domain_shift" in c["warnings"]


def test_unknown_repo_low_signal_input_goes_to_review(client):
    j = client.post("/triage", json={"title": "x", "repo": "someone/else"}).json()
    c = j["classification"]
    assert c["review_status"] == "needs_human_review" and c["category"] is None
    assert "low_confidence" in c["review_reasons"]
    assert "repository_not_in_training_corpus" in c["warnings"]
    assert j["missing_information"]["complete"] is False


def test_triage_is_deterministic(client):
    assert client.post("/triage", json=BUG).json() == client.post("/triage", json=BUG).json()


@pytest.mark.parametrize(
    "payload",
    [
        {"title": ""},
        {"title": "a" * 513},
        {"title": "ok", "body": "b" * 65_537},
        {"title": "ok", "repo": "not a repo"},
        {"title": "ok", "repo": "a/b/c"},
        {"title": "ok", "issue_number": 0},
        {"body": "no title"},
    ],
)
def test_invalid_requests_are_rejected(client, payload):
    assert client.post("/triage", json=payload).status_code == 422


def test_model_endpoint_reports_threshold_and_limitations(client):
    j = client.get("/model").json()
    assert j["abstention"]["threshold"] == 0.6
    assert "0/141" in j["known_limitations"]["question_support"]
    assert "not demonstrated" in j["known_limitations"]["generalisation"]


def test_model_unavailable_returns_503(client, monkeypatch):
    def boom():
        raise ArtifactError("missing")

    monkeypatch.setattr(main, "get_model", boom)
    assert client.post("/triage", json=BUG).status_code == 503
    assert client.get("/model").status_code == 503


def test_duplicates_come_from_index_and_exclude_self(client):
    records = [
        {"repo": "frappe/erpnext", "number": 1, "html_url": "u1", "created_at": "2020-01-01T00:00:00Z", "title": "Sales Invoice crashes on submit", "body": "Internal server error when submitting a sales invoice"},
        {"repo": "frappe/erpnext", "number": 2, "html_url": "u2", "created_at": "2020-01-02T00:00:00Z", "title": "Add dark mode", "body": "Please add a dark theme"},
        {"repo": "frappe/frappe", "number": 3, "html_url": "u3", "created_at": "2020-01-03T00:00:00Z", "title": "Sales Invoice crashes on submit", "body": "same text other repo"},
    ]
    index = DuplicateIndex(build_index(records, {}, min_df=1))
    main.app.dependency_overrides[main.get_duplicate_index] = lambda: index
    d = client.post("/triage", json=BUG).json()["duplicates"]
    assert d["status"] == "prototype_not_evaluated"
    assert [x["number"] for x in d["candidates"]] == [1]
    assert all(x["repo"] == "frappe/erpnext" for x in d["candidates"])
    d = client.post("/triage", json=BUG | {"issue_number": 1}).json()["duplicates"]
    assert d["candidates"] == []


# Routes that may mutate GitHub state. Anything not listed here must stay read-only.
# Adding an entry is a deliberate, reviewed change to the security model.
APPROVED_WRITE_ROUTES = {
    "/triage",  # advisory analysis only; makes no GitHub call
    "/webhooks/github",  # signature-verified; only ever creates a PENDING proposal
    "/auth/login",  # local dev login (AUTH_DEV_LOGIN=1)
    "/auth/logout",
    "/approvals/{proposal_id}/approve",
    "/approvals/{proposal_id}/reject",
    "/approvals/{proposal_id}/revoke",
    "/approvals/{proposal_id}/execute",  # the single approved-action executor
    "/approvals/{proposal_id}/feedback",
}
APPROVED_MUTATING_METHODS = {"GET", "HEAD", "POST", "PATCH", "DELETE"}


def test_only_allowlisted_routes_can_write():
    methods = {m for r in main.app.routes if hasattr(r, "methods") for m in r.methods}
    assert methods <= APPROVED_MUTATING_METHODS
    posts = {r.path for r in main.app.routes if "POST" in getattr(r, "methods", set())}
    assert posts <= APPROVED_WRITE_ROUTES, posts - APPROVED_WRITE_ROUTES
    # `main.py` itself never imports the write client or the executor: the
    # automation router is its only link to the mutation layer.
    tree = ast.parse(Path(main.__file__).read_text())
    imported = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    imported |= {(n.module or "").split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    imported |= {a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for a in n.names}
    assert not imported & {"github_app", "executor", "GitHubAppClient", "execute_proposal"}


def test_ml_and_triage_modules_import_no_network_clients():
    """The triage engine stays free of network clients and of the automation layer."""
    src = Path(main.__file__).parent
    for f in [src / "main.py", *sorted((src / "triage").glob("*.py"))]:
        tree = ast.parse(f.read_text())
        names = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        names |= {(n.module or "").split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        assert not names & {"urllib", "requests", "httpx", "http", "socket", "aiohttp"}, f
    # `main.py` reaches the automation layer only through its router module.
    allowed_automation = {"automation", "config", "api", "router", "ensure_database"}
    tree = ast.parse((src / "main.py").read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("automation"):
            assert {a.name for a in node.names} <= allowed_automation, [a.name for a in node.names]
    for f in sorted((src / "triage").glob("*.py")):
        tree = ast.parse(f.read_text())
        names = {(n.module or "").split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        assert "automation" not in names, f


def test_confidence_just_below_threshold_is_reviewed_not_rounded_up(client):
    from dataclasses import replace

    real = main.get_model()

    class JustBelow:
        version, threshold, training_repos = real.version, real.threshold, real.training_repos

        def predict(self, title, body, repo):
            return replace(real.predict(title, body, repo), candidate_category="Bug", confidence=0.59996)

    main.app.dependency_overrides[main.model_dep] = lambda: JustBelow()
    c = client.post("/triage", json=BUG).json()["classification"]
    assert c["review_status"] == "needs_human_review" and c["category"] is None
    assert "low_confidence" in c["review_reasons"]


def test_repo_name_is_case_insensitive(client):
    j = client.post("/triage", json={**FRAPPE_DOC, "repo": "Frappe/Frappe"}).json()
    assert j["repo"] == "frappe/frappe"
    assert "repository_not_in_training_corpus" not in j["classification"]["warnings"]
