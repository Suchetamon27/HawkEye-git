import pytest

from src.triage.missing_info import detect_missing, unanswered_sections
from src.triage.policy import AUTO, REVIEW, review_decision
from src.triage.urgency import score_urgency

REPOS = ["frappe/erpnext", "frappe/frappe", "frappe/helpdesk", "scikit-learn/scikit-learn"]


@pytest.mark.parametrize("cand,conf,repo,status,reasons,warnings", [
    ("Question/Support", 0.99, "frappe/erpnext", REVIEW, ["question_support_abstention"], []),
    ("Question/Support", 0.40, "frappe/erpnext", REVIEW, ["question_support_abstention", "low_confidence"], []),
    ("Bug", 0.5999, "frappe/erpnext", REVIEW, ["low_confidence"], []),
    ("Bug", 0.60, "frappe/erpnext", AUTO, [], []),
    ("Documentation", 0.90, "frappe/frappe", AUTO, [], ["documentation_domain_shift"]),
    ("Documentation", 0.90, "scikit-learn/scikit-learn", AUTO, [], []),
    ("Feature Request", 0.90, "other/repo", AUTO, [], ["repository_not_in_training_corpus"]),
])
def test_review_decision(cand, conf, repo, status, reasons, warnings):
    d = review_decision(cand, conf, 0.60, repo, REPOS)
    assert d["review_status"] == status
    assert d["review_reasons"] == reasons
    assert d["warnings"] == warnings
    assert d["category"] == (cand if status == AUTO else None)


@pytest.mark.parametrize("text,rule", [
    ("XSS vulnerability in web form", "security"),
    ("All customer data was deleted after patch", "data_loss"),
    ("Wrong amount in GL entry for purchase invoice", "financial_integrity"),
    ("Site is down with Internal Server Error", "outage_or_crash"),
    ("This is a blocker for our go-live", "blocking"),
    ("Report used to work in v14", "regression"),
    ("Happens in production for all users", "production_impact"),
    ("Traceback (most recent call last):\nKeyError: 'x'", "error_evidence"),
])
def test_each_urgency_rule_fires_with_evidence(text, rule):
    u = score_urgency(text, "")
    s = {x["rule"]: x for x in u["signals"]}
    assert rule in s and s[rule]["evidence"] and s[rule]["evidence"].lower() in text.lower()


def test_urgency_levels_and_cap():
    assert score_urgency("Add dark mode", "It would be nice")["level"] == "low"
    assert score_urgency("Add dark mode", "")["score"] == 0
    assert score_urgency("Report used to work", "")["level"] == "medium"
    assert score_urgency("Security issue", "")["level"] == "high"
    every = "security data loss wrong total crash blocker regression in production Traceback (most recent call last)"
    u = score_urgency(every, "")
    assert u["score"] == 100 and u["level"] == "critical"
    assert "Not validated" in u["note"]


def test_missing_info_bug_complete_and_incomplete():
    ok = detect_missing("", "", "Report fails. Steps to reproduce: open report. Expected totals, actual error. Version v15.1", "Bug")
    assert ok["complete"] and ok["missing"] == []
    bad = detect_missing("", "", "Report fails when I open it in the browser on my laptop today", "Bug")
    fields = {m["field"]: m["severity"] for m in bad["missing"]}
    assert not bad["complete"]
    assert fields == {"steps_to_reproduce": "required", "expected_vs_actual": "required", "version": "recommended", "error_output_or_screenshot": "recommended"}


def test_missing_info_short_description_and_other_classes():
    assert detect_missing("", "", "broken", "Bug")["missing"][0]["field"] == "description"
    f = detect_missing("", "", "Add an export button to the stock balance report page please team", "Feature Request")
    assert [m["field"] for m in f["missing"]] == ["problem_or_use_case"]
    d = detect_missing("", "", "The explanation of fiscal year closing is confusing for new users here", "Documentation")
    assert [m["field"] for m in d["missing"]] == ["documentation_location"]
    q = detect_missing("", "", "How can I configure outgoing email for my company account setup please", "Question/Support")
    assert q["complete"] and [m["field"] for m in q["missing"]] == ["version"]


def test_unanswered_template_sections():
    body = "### Version\n\n_No response_\n\n### Module\n\naccounts\n\n**Steps**\n_No response_\n"
    assert unanswered_sections(body) == ["Version", "Steps"]
    r = detect_missing("", body, "x " * 20, "Feature Request")
    assert r["missing"][-1]["field"] == "unanswered_template_sections"


def test_missing_info_counts_answered_template_headings():
    from cleaning import clean_issue

    body = "### Steps to reproduce\nOpen a sales invoice and click submit\n\n### Expected behavior\nIt saves.\n\n### Version\n_No response_\n\n<!-- ### Actual behavior -->"
    r = detect_missing("Invoice fails", body, clean_issue("Invoice fails", body)["text_clean"], "Bug")
    fields = {m["field"] for m in r["missing"]}
    assert "steps_to_reproduce" not in fields and "expected_vs_actual" not in fields
    assert "version" in fields


def test_missing_info_ignores_unanswered_headings():
    body = "### Steps to reproduce\n_No response_\n\n### Expected behavior\n\n### Description\nThe sales report shows wrong totals for some customers today"
    fields = {m["field"] for m in detect_missing("", body, "The sales report shows wrong totals for some customers today", "Bug")["missing"]}
    assert {"steps_to_reproduce", "expected_vs_actual"} <= fields


def test_missing_info_template_leftovers_do_not_answer_headings():
    from cleaning import clean_issue

    boiler = {"please describe the steps here."}
    body = "### Steps to reproduce\n- [ ] I searched existing issues\n\n### Expected behavior\nPlease describe the steps here.\n\n### Description\nThe sales report shows wrong totals for some customers today"
    text = clean_issue("", body, boiler)["text_clean"]
    fields = {m["field"] for m in detect_missing("", body, text, "Bug")["missing"]}
    assert {"steps_to_reproduce", "expected_vs_actual"} <= fields
