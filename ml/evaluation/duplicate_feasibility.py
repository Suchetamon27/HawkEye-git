"""Duplicate-retrieval ground-truth feasibility (offline, no API calls).

Mines explicit duplicate references from issue titles/bodies (Search hits for
"duplicate of") and from comments of duplicate-labelled issues, then writes a
candidate list for manual review: positive candidates (explicit references) and
hard-negative candidates (most similar same-repo issue that is not linked).
Nothing here is marked as reviewed; review verdicts are left blank.

Comments are used only to build evaluation ground truth, never as classifier
inputs.

Usage:
    python ml/evaluation/duplicate_feasibility.py
"""

from __future__ import annotations

import csv
import gzip
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ml" / "data"))

from fetch_snapshot import CORPUS, RAW_DIR  # noqa: E402
from prepare_dataset import DATASET, OUT_DIR  # noqa: E402

OUT_JSON = ROOT / "docs" / "phase1" / "duplicate_feasibility.json"
OUT_CSV = OUT_DIR / "duplicate_candidates.csv"
CSV_COLS = ["repo", "issue", "other", "issue_url", "other_url", "candidate_type", "evidence", "review_verdict", "reviewer"]


def merge_reviews(rows: list[list[Any]], path: Path) -> list[list[Any]]:
    """Keep verdicts, reviewers and manually added rows from an existing sheet."""
    if not path.exists():
        return rows
    with open(path, newline="", encoding="utf-8") as fh:
        old = list(csv.DictReader(fh))
    key = lambda r: (str(r[0]), str(r[1]), str(r[2]), str(r[5]))  # noqa: E731
    by_key = {(o["repo"], o["issue"], o["other"], o["candidate_type"]): o for o in old}
    out = []
    for r in rows:
        o = by_key.pop(key(r), None)
        out.append(r[:7] + [o["review_verdict"], o["reviewer"]] if o else r)
    out += [[o[c] for c in CSV_COLS] for o in old if (o["repo"], o["issue"], o["other"], o["candidate_type"]) in by_key]
    return out

REF = re.compile(
    r"\b(?:duplicate|dupe?)\s+(?:of\s+)?(?:issue\s+)?"
    r"(?:(?:https?://github\.com/)?(?P<repo>[\w.-]+/[\w.-]+)(?:/issues/|#)|#)(?P<num>\d+)",
    re.I,
)


def refs(text: str, repo: str) -> list[int]:
    out = []
    for m in REF.finditer(text or ""):
        if m.group("repo") and m.group("repo").lower() != repo.lower():
            continue
        out.append(int(m.group("num")))
    return out


def load_gz(path: Path) -> list[dict[str, Any]]:
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        return [json.loads(line) for line in fh]


def main() -> int:
    raw = load_gz(RAW_DIR / "issues.jsonl.gz")
    comments = {c["issue"]: c["comments"] for c in load_gz(RAW_DIR / "comments.jsonl.gz")}
    dataset = [r for r in load_gz(DATASET) if not r["excluded"]]
    known = {(r["repo"], r["number"]) for r in raw}
    in_dataset = {(r["repo"], r["number"]): r for r in dataset}

    pairs: dict[tuple[str, int, int], set[str]] = defaultdict(set)
    phrase_hits, phrase_no_body_ref, labelled = Counter(), Counter(), Counter()
    for it in raw:
        repo = it["repo"]
        if it["kind"] == "dup_phrase":
            phrase_hits[repo] += 1
            found = [n for n in refs((it["title"] or "") + "\n" + (it["body"] or ""), repo) if n != it["number"]]
            if not found:
                phrase_no_body_ref[repo] += 1
            for n in found:
                pairs[(repo, it["number"], n)].add("body_or_title")
        elif it["kind"] == "dup_label":
            labelled[repo] += 1
            key = f"{repo}#{it['number']}"
            for c in comments.get(key, []):
                for n in refs(c.get("body") or "", repo):
                    if n != it["number"]:
                        pairs[(repo, it["number"], n)].add("comment_on_duplicate_labelled")
    labelled_with_ref = Counter(repo for (repo, a, _), ev in pairs.items() if "comment_on_duplicate_labelled" in ev)

    per_repo: dict[str, dict[str, Any]] = {}
    for repo in CORPUS:
        ps = [(a, b, ev) for (r, a, b), ev in pairs.items() if r == repo]
        per_repo[repo] = {
            "dup_phrase_search_hits_fetched": phrase_hits[repo],
            "hits_without_reference_in_title_body": phrase_no_body_ref[repo],
            "duplicate_labelled_fetched": labelled[repo],
            "duplicate_labelled_with_comment_reference": len({a for (r, a, _), ev in pairs.items() if r == repo and "comment_on_duplicate_labelled" in ev}),
            "reference_pairs": len(ps),
            "pairs_target_fetched_in_snapshot": sum((repo, b) in known for a, b, _ in ps),
            "pairs_both_in_classification_dataset": sum((repo, a) in in_dataset and (repo, b) in in_dataset for a, b, _ in ps),
            "distinct_query_issues": len({a for a, _, _ in ps}),
        }

    rows = []
    hard_neg = hard_negatives(pairs, dataset)
    for (repo, a, b), ev in sorted(pairs.items()):
        rows.append([repo, a, b, f"https://github.com/{repo}/issues/{a}", f"https://github.com/{repo}/issues/{b}", "positive_candidate", "+".join(sorted(ev)), "", ""])
    for repo, a, b, cos in hard_neg:
        rows.append([repo, a, b, f"https://github.com/{repo}/issues/{a}", f"https://github.com/{repo}/issues/{b}", "hard_negative_candidate", f"tfidf_cosine={cos:.3f}", "", ""])
    rows = merge_reviews(rows, OUT_CSV)
    OUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT_CSV, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(CSV_COLS)
        w.writerows(rows)
    total = len(pairs)
    summary = {
        "per_repo": per_repo,
        "total_reference_pairs": total,
        "distinct_query_issues": len({(r, a) for r, a, _ in pairs}),
        "hard_negative_candidates": len(hard_neg),
        "labelled_with_comment_reference": dict(labelled_with_ref),
        "reviewed_pairs": 0,
        "notes": [
            "Reference pairs are syntactic matches of 'duplicate of #N' (or URL) in the same repo; they are unreviewed candidates.",
            "Phrase hits without a title/body reference matched in comments, which were not fetched for them (budget).",
            "Hard negatives: for each positive query issue in the classification dataset, the most TF-IDF-similar same-repo dataset issue that is not linked to it.",
        ],
    }
    OUT_JSON.write_text(json.dumps(summary, indent=1) + "\n")
    print(json.dumps(summary, indent=1))
    return 0


def hard_negatives(pairs: dict[tuple[str, int, int], set[str]], dataset: list[dict[str, Any]]) -> list[tuple[str, int, int, float]]:
    from sklearn.feature_extraction.text import TfidfVectorizer

    linked = defaultdict(set)
    for repo, a, b in pairs:
        linked[(repo, a)].add(b)
        linked[(repo, b)].add(a)
    out = []
    by_repo = defaultdict(list)
    for r in dataset:
        by_repo[r["repo"]].append(r)
    for repo, rs in by_repo.items():
        queries = [i for i, r in enumerate(rs) if (repo, r["number"]) in linked]
        if not queries:
            continue
        x = TfidfVectorizer(sublinear_tf=True, min_df=1).fit_transform([r["text_clean"] for r in rs])
        sims = (x[queries] @ x.T).toarray()
        for qi, i in enumerate(queries):
            a = rs[i]["number"]
            for j in sims[qi].argsort()[::-1]:
                b = rs[j]["number"]
                if b != a and b not in linked[(repo, a)] and rs[j]["group_id"] != rs[i]["group_id"]:
                    out.append((repo, a, b, float(sims[qi][j])))
                    break
    return out


if __name__ == "__main__":
    raise SystemExit(main())
