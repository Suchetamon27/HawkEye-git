import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "ml" / "data"))
sys.path.insert(0, str(ROOT / "ml" / "evaluation"))

import duplicate_feasibility as d  # noqa: E402
import fetch_snapshot as f  # noqa: E402
import prepare_dataset as p  # noqa: E402


def test_date_slices_are_contiguous_and_cover_window():
    s = f.date_slices("2015-07-01", "2026-12-14", 10)
    assert s[0][0] == "2015-07-01" and s[-1][1] == "2026-12-14"
    from datetime import date, timedelta
    for (_, end), (start, _) in zip(s, s[1:]):
        assert date.fromisoformat(start) - date.fromisoformat(end) == timedelta(days=1)


def test_plan_slices_large_classes_and_paginates_small_ones():
    qs = f.plan_queries(json.loads(f.AUDIT_JSON.read_text()))
    cls = [q for q in qs if q.kind == "class"]
    erp_bug = [q for q in cls if q.repo == "frappe/erpnext" and q.cls == "Bug"]
    assert len(erp_bug) == f.SLICES and all(q.max_pages == 1 and "created:" in q.q for q in erp_bug)
    hd_bug = [q for q in cls if q.repo == "frappe/helpdesk" and q.cls == "Bug"]
    assert len(hd_bug) == 1 and hd_bug[0].max_pages == 4
    assert not [q for q in cls if q.repo == "frappe/frappe" and q.cls == "Question/Support"]
    assert {q.repo for q in qs} == set(f.CORPUS)


def test_query_pagination_respects_total_and_search_limit():
    q = f.Query("x", "class", "o/r", "q", max_pages=10)
    assert q.more_pages()
    q.pages_done, q.total_count = 1, 150
    assert q.more_pages()
    q.pages_done = 2
    assert not q.more_pages()
    q.total_count, q.pages_done = 5000, 10
    assert not q.more_pages()


def test_top_up_prefers_classes_short_of_cap():
    a = f.Query("a", "class", "r", "q", "Bug", ("2015-07-01", "2016-08-21"), total_count=300, pages_done=1, items=[{}] * 100)
    b = f.Query("b", "class", "r", "q", "Documentation", ("2015-07-01", "2016-08-21"), total_count=300, pages_done=1, items=[{}] * 50)
    full = f.Query("c", "class", "r2", "q", "Bug", ("2015-07-01", "2016-08-21"), total_count=5000, pages_done=1, items=[{}] * 1000)
    order = f.Fetcher.top_up_order([a, b, full])
    assert [q.qid for q in order] == ["b", "a"]


def test_top_ups_stop_once_class_reaches_cap(monkeypatch):
    monkeypatch.setattr(f, "CAP", 150)
    qs = [f.Query(f"s{i}", "class", "r", "q", "Bug", (f"2015-0{i + 1}-01", f"2015-0{i + 1}-28"), total_count=300, pages_done=1, items=[{}] * 40) for i in range(3)]
    fe = f.Fetcher(client=SimpleNamespace(remaining_budget=10), queries=qs)
    pages = []

    def fake_page(q):
        pages.append(q.qid)
        q.pages_done += 1
        q.items.extend([{}] * 100)

    fe.page = fake_page
    fe.run_top_ups(qs)
    assert pages == ["s0"]


def test_title_prefix_stripping():
    assert p.strip_title_prefix("[Bug] Sales invoice fails") == ("Sales invoice fails", "[Bug]")
    assert p.strip_title_prefix("Feature Request: add GST") == ("add GST", "Feature Request:")
    assert p.strip_title_prefix("ENH add sample_weight") == ("add sample_weight", "ENH")
    assert p.strip_title_prefix("DOC: fix typo")[0] == "fix typo"
    assert p.strip_title_prefix("feat(stock): batch") == ("batch", "feat(stock):")
    assert p.strip_title_prefix("Documentation of the API is wrong")[1] == ""
    assert p.strip_title_prefix("Bugfix release broke login")[1] == ""
    assert p.strip_title_prefix("enh lowercase not stripped")[1] == ""


def test_structural_clean_and_boilerplate():
    body = "<!-- hidden -->\n### Information about bug\nIt crashes\n**Version**\n_No response_\n- [x] I searched\nreal text"
    lines, stats = p.structural_clean(body)
    assert [x for x, _ in lines] == ["", "It crashes", "real text"]
    assert stats["headings"] == 1 and stats["html_comments"] == 1 and stats["checkbox_lines"] == 1
    docs = [[("Steps to reproduce", False), ("Traceback (most recent call last):", True), (f"unique {i}", False)] for i in range(25)]
    boiler = p.boilerplate_lines(docs)
    assert boiler == {"steps to reproduce"}
    assert p.finish_body(docs[0], boiler) == ("Traceback (most recent call last):\nunique 0", 1)


def test_code_fence_lines_are_kept_verbatim():
    lines, stats = p.structural_clean("```\n# not a heading\n```\n# Heading")
    assert lines == [("```", True), ("# not a heading", True), ("```", True)]
    assert stats["headings"] == 1


def test_nested_fence_closes_only_on_matching_marker():
    body = "````md\n```python\n# comment\n```\n# still code\n````\n# Heading"
    lines, stats = p.structural_clean(body)
    assert [x for x, c in lines if c] == ["````md", "```python", "# comment", "```", "# still code", "````"]
    assert stats["headings"] == 1


def test_fences_inside_list_items_are_detected():
    body = "1. Run:\n    ```python\n# comment\n    ```\n- ```\n## not heading\n  ```\n# Heading"
    lines, stats = p.structural_clean(body)
    assert ("# comment", True) in lines and ("## not heading", True) in lines
    assert stats["headings"] == 1


def test_enforce_cap_keeps_time_spread():
    rows = [{"repo": "r", "target": "Bug", "number": i, "created_at": f"2020-01-{i + 1:02d}", "excluded": None} for i in range(10)]
    rows.append({"repo": "r", "target": "Bug", "number": 99, "created_at": "2020-02-01", "excluded": "bot_author"})
    p.enforce_cap(rows, cap=4)
    kept = [r["number"] for r in rows if not r["excluded"]]
    assert kept == [0, 3, 6, 9]
    assert rows[-1]["excluded"] == "bot_author"


def test_token_count_handles_non_latin_text():
    assert len(p.TOKEN.findall("كيف عمل واجهات جديده")) == 4


def test_chronological_split_keeps_groups_and_order():
    groups = [{"gid": i, "size": 1, "date": f"2020-01-{i + 1:02d}", "cls": "Bug"} for i in range(20)]
    groups.append({"gid": 99, "size": 3, "date": "2019-12-31", "cls": "Bug"})
    a = p.chronological_split(groups, per_class=False)
    assert a[99] == "train"
    order = ["train", "val", "test"]
    seq = [a[g["gid"]] for g in sorted(groups, key=lambda g: g["date"])]
    assert seq == sorted(seq, key=order.index)


def test_union_find():
    uf = p.UnionFind(4)
    uf.union(0, 2)
    uf.union(2, 3)
    assert uf.find(3) == uf.find(0) != uf.find(1)


def test_duplicate_reference_parsing():
    assert d.refs("Duplicate of #123", "o/r") == [123]
    assert d.refs("dup of https://github.com/o/r/issues/45", "o/r") == [45]
    assert d.refs("duplicate of other/repo#9", "o/r") == []
    assert d.refs("Closes #5", "o/r") == []


def test_fetch_refuses_to_overwrite_snapshot(tmp_path, monkeypatch):
    (tmp_path / "issues.jsonl.gz").write_bytes(b"x")
    monkeypatch.setattr(f, "RAW_DIR", tmp_path)
    with pytest.raises(SystemExit):
        f.main(["--max-calls", "0"])


def test_duplicate_sheet_keeps_review_work(tmp_path):
    path = tmp_path / "c.csv"
    path.write_text(
        ",".join(d.CSV_COLS) + "\n"
        "r,1,2,u1,u2,positive_candidate,body_or_title,duplicate,alice\n"
        "r,5,6,u5,u6,positive_candidate,manual,duplicate,bob\n"
    )
    new = [["r", 1, 2, "u1", "u2", "positive_candidate", "body_or_title", "", ""], ["r", 3, 4, "u3", "u4", "positive_candidate", "body_or_title", "", ""]]
    out = d.merge_reviews(new, path)
    assert out[0][7:] == ["duplicate", "alice"]
    assert out[1][7:] == ["", ""]
    assert out[2] == ["r", "5", "6", "u5", "u6", "positive_candidate", "manual", "duplicate", "bob"]
