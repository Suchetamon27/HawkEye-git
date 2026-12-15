import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import prepare_dataset as p  # noqa: E402
from cleaning import clean_issue  # noqa: E402


def test_clean_issue_matches_dataset_pipeline_steps():
    title = "[Bug] Stock entry fails"
    body = "<!-- hint -->\n### Steps\n1. Open\n**Version**\n_No response_\n- [x] searched\n```\n# kept comment\n```\nthanks"
    boiler = {"thanks"}
    lines, _ = p.structural_clean(body)
    want_body, _ = p.finish_body(lines, boiler)
    want_title, prefix = p.strip_title_prefix(title)
    got = clean_issue(title, body, boiler)
    assert got["title_clean"] == want_title == "Stock entry fails"
    assert got["body_clean"] == want_body
    assert got["text_clean"] == (want_title + "\n\n" + want_body).strip()
    assert got["title_prefix_removed"] == prefix == "[Bug]"
    assert "# kept comment" in got["body_clean"] and "thanks" not in got["body_clean"]


def test_clean_issue_handles_empty_input():
    assert clean_issue("", "")["text_clean"] == ""
    assert clean_issue("Title only", None)["text_clean"] == "Title only"


def test_strip_html_comments_matches_regex():
    import random

    from cleaning import HTML_COMMENT, strip_html_comments

    rng = random.Random(0)
    cases = ["", "a<!-- x -->b", "<!---->", "<!-->", "<!--->", "<!-- a --> <!-- b", "<!-- <!-- x --> -->", "x-->y<!--z-->"]
    cases += ["".join(rng.choice(["<!--", "-->", "-", "!", "<", ">", "a", "\n"]) for _ in range(40)) for _ in range(2000)]
    for c in cases:
        assert strip_html_comments(c) == HTML_COMMENT.subn("", c), c


def test_strip_html_comments_is_linear_on_unclosed_comments():
    import time

    from cleaning import strip_html_comments

    start = time.perf_counter()
    strip_html_comments("<!--" * 16384)
    assert time.perf_counter() - start < 0.5
