"""Priority engine, clarification questions and the optional LLM guardrails."""

from __future__ import annotations

import pytest

from src.automation import llm
from src.triage.clarification import build_questions
from src.triage.priority import WEIGHTS, score_priority
from src.triage.urgency import score_urgency


def test_priority_weights_sum_to_one_and_are_the_documented_formula():
    assert WEIGHTS == {"severity": 0.35, "impact": 0.30, "urgency": 0.20, "blocking": 0.15}
    assert sum(WEIGHTS.values()) == pytest.approx(1.0)


def test_priority_components_are_normalised_and_add_up_to_the_score():
    p = score_priority("XSS vulnerability in production for all users", "This is a blocker for our go-live. Data loss.", "Bug")
    assert all(0.0 <= v <= 1.0 for v in p["components"].values())
    recomputed = 100 * sum(WEIGHTS[k] * p["components"][k] for k in WEIGHTS)
    assert p["score"] == pytest.approx(recomputed, abs=0.11)
    assert p["recommended_priority"] == "critical"
    assert p["is_ml_model"] is False and p["method"] == "weighted_rules_v1"
    assert "not validated" in p["note"].lower() or "not an ML model" in p["note"].lower()


def test_serious_bug_outranks_a_polish_feature_request():
    bug = score_priority("Crash on submit", "Internal server error, data loss, all users in production affected", "Bug")
    feature = score_priority("Add dark mode", "It would be nice to have a dark theme", "Feature Request")
    assert bug["score"] > feature["score"]
    assert bug["recommended_priority"] in ("high", "critical") and feature["recommended_priority"] == "low"


def test_priority_is_separate_from_urgency_and_exposes_evidence():
    text = "Security vulnerability found in production"
    urgency = score_urgency(text, "")
    p = score_priority(text, "", "Bug", urgency=urgency)
    assert p["components"]["urgency"] == pytest.approx(urgency["score"] / 100, abs=1e-4)
    rules = {e["rule"] for e in p["evidence"]}
    assert "security" in rules and "production_environment" in rules
    assert all(e.get("component") for e in p["evidence"])


def test_priority_explanation_states_weights_and_component_values():
    p = score_priority("Site is down in production", "Customers are affected, blocker", "Bug")
    assert "Priority score" in p["explanation"] and "severity" in p["explanation"]
    assert "Heuristic weights, not fitted to data." in p["explanation"]


def test_blocking_value_rises_with_explicit_blocker_language():
    plain = score_priority("Slow report", "Takes a while to load", "Bug")
    blocked = score_priority("Slow report", "This is a blocker, no workaround exists", "Bug")
    assert blocked["components"]["blocking"] > plain["components"]["blocking"] == 0.0


def test_clarification_questions_are_deterministic_and_ordered():
    missing = {
        "missing": [
            {"field": "version", "severity": "recommended", "message": "State the version."},
            {"field": "steps_to_reproduce", "severity": "required", "message": "Add steps."},
            {"field": "steps_to_reproduce", "severity": "required", "message": "duplicate"},
            {"field": "unanswered_template_sections", "severity": "recommended", "message": "Template sections left as '_No response_': Version, Module."},
        ]
    }
    questions = build_questions(missing)
    assert [q["field"] for q in questions] == ["steps_to_reproduce", "version", "unanswered_template_sections"]
    assert "left as '_No response_' (Version, Module)" in questions[2]["question"]
    assert build_questions(missing) == questions  # deterministic


def test_clarification_question_for_unknown_field_uses_a_generic_template():
    q = build_questions({"missing": [{"field": "affected_module", "severity": "required", "message": "m"}]})
    assert q[0]["field"] == "affected_module" and "affected module" in q[0]["question"]


# ---- optional LLM ------------------------------------------------------------------


def test_llm_is_off_when_no_key_is_configured(automation_env):
    assert llm.enabled() is False
    result = llm.assist("t", "b", missing_questions=[], category="Bug")
    assert result["enabled"] is False and result["used"] is False and result["error"] == "llm_disabled"


def _fake_llm(monkeypatch, content):
    from src.automation import http_client

    calls = []

    def fake_request(method, url, *, headers=None, json_body=None, timeout=15, allowed_methods=None):
        calls.append({"url": url, "json_body": json_body, "headers": headers})
        return 200, {"choices": [{"message": {"content": content}}]}, {}

    monkeypatch.setattr(llm, "request_json", fake_request)
    return calls


def test_llm_output_is_schema_validated_and_used_when_valid(automation_env, monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.setenv("LLM_BASE_URL", "https://llm.example/v1")
    monkeypatch.setenv("LLM_MODEL", "test-model")
    calls = _fake_llm(monkeypatch, '{"summary": "The invoice submit path raises a validation error.", "clarification_message": "Could you share the traceback?"}')
    result = llm.assist("Invoice fails", "body", missing_questions=[{"field": "version", "question": "Which version?"}], category="Bug")
    assert result["used"] is True and result["model"] == "test-model"
    assert result["summary"].startswith("The invoice submit path")
    sent = calls[0]["json_body"]
    assert calls[0]["url"] == "https://llm.example/v1/chat/completions"
    assert "never decide the category" in sent["messages"][0]["content"].lower()
    assert "tools" not in sent and "functions" not in sent
    assert calls[0]["headers"]["Authorization"] == "Bearer test-key"


def test_llm_category_and_label_fields_are_discarded(automation_env, monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    _fake_llm(monkeypatch, '{"summary": "s", "clarification_message": "c", "category": "Feature Request", "labels": ["bug"], "priority": "critical"}')
    result = llm.assist("t", "b", missing_questions=[], category="Bug")
    assert result["used"] is True
    assert set(result) == {"enabled", "used", "model", "summary", "clarification_message", "error"}
    assert "category" not in result and "labels" not in result


@pytest.mark.parametrize(
    "content,error",
    [
        ("not json at all", "not_json"),
        ('{"summary": "", "clarification_message": "c"}', "schema_invalid"),
        ('{"summary": 5, "clarification_message": "c"}', "schema_invalid"),
        ('{"clarification_message": "c"}', "schema_invalid"),
        ("[" * 50, "not_json"),
    ],
)
def test_invalid_llm_output_degrades_to_no_llm(automation_env, monkeypatch, content, error):
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    _fake_llm(monkeypatch, content)
    result = llm.assist("t", "b", missing_questions=[], category="Bug")
    assert result["used"] is False and result["error"] == error and result["summary"] is None


def test_llm_http_failure_degrades_quietly(automation_env, monkeypatch):
    from src.automation import http_client

    monkeypatch.setenv("LLM_API_KEY", "test-key")

    def boom(*_a, **_k):
        raise http_client.HttpError(500, "upstream exploded")

    monkeypatch.setattr(llm, "request_json", boom)
    result = llm.assist("t", "b", missing_questions=[], category="Bug")
    assert result["used"] is False and result["error"] == "http_500"


def test_llm_never_receives_the_whole_body_beyond_the_cap(automation_env, monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    calls = _fake_llm(monkeypatch, '{"summary": "s", "clarification_message": "c"}')
    llm.assist("t", "x" * 50_000, missing_questions=[], category="Bug")
    prompt = calls[0]["json_body"]["messages"][1]["content"]
    assert len(prompt) < llm.MAX_INPUT_CHARS + 1000
