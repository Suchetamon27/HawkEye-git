from src.triage.duplicates import DuplicateIndex, build_index


def rec(repo, n, title, body=""):
    return {"repo": repo, "number": n, "html_url": f"https://github.com/{repo}/issues/{n}", "created_at": "2021-01-01T00:00:00Z", "title": title, "body": body}


RECORDS = [
    rec("frappe/erpnext", 10, "POS invoice total wrong", "total is wrong in POS"),
    rec("frappe/erpnext", 11, "POS invoice total wrong", "total is wrong in POS"),
    rec("frappe/erpnext", 12, "Payroll email not sent"),
    rec("frappe/erpnext", 10, "duplicate record of 10 is ignored"),
    rec("frappe/frappe", 20, "POS invoice total wrong", "total is wrong in POS"),
]


def idx():
    return DuplicateIndex(build_index(RECORDS, {}, min_df=1))


def test_index_deduplicates_records():
    assert len(idx()) == 4


def test_search_is_same_repo_sorted_and_tie_broken_by_number():
    hits = idx().search("frappe/erpnext", "POS invoice total wrong")
    assert [h["number"] for h in hits] == [10, 11]
    assert hits[0]["similarity"] == hits[1]["similarity"] > 0
    assert all(h["repo"] == "frappe/erpnext" for h in hits)


def test_search_excludes_self_limits_k_and_drops_zero_similarity():
    i = idx()
    assert [h["number"] for h in i.search("frappe/erpnext", "POS invoice total wrong", exclude_number=10)] == [11]
    assert len(i.search("frappe/erpnext", "POS invoice total wrong", k=1)) == 1
    assert i.search("frappe/erpnext", "zzzz qqqq") == []
    assert i.search("unknown/repo", "POS invoice") == []
