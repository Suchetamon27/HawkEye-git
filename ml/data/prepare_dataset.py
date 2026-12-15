"""Build the versioned Phase 1 dataset from the raw snapshot (offline, no API calls).

Steps: strict-label verification, exclusions, template/prefix cleaning (original
text kept), exact + near-duplicate grouping BEFORE splitting, Frappe
Documentation transfer slice, chronological split, manifest.

Usage:
    python ml/data/prepare_dataset.py
"""

from __future__ import annotations

import csv
import gzip
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

sys.path.insert(0, str(Path(__file__).resolve().parent))

from audit_repos import CLASSES, classify_labels  # noqa: E402
from fetch_snapshot import CAP, LOG_JSON, RAW_DIR, WINDOW  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
VERSION = "v1"
OUT_DIR = ROOT / "ml" / "data" / "snapshots" / VERSION
DATASET = RAW_DIR / "dataset.jsonl.gz"
LEAKAGE_JSON = ROOT / "docs" / "phase1" / "leakage_audit.json"

SPLIT = (0.70, 0.15, 0.15)
MIN_EVAL_PER_CLASS = 30
NEAR_DUP_COSINE = 0.85
MIN_TOKENS = 3
BOILERPLATE_MIN_DOCS = 20
BOILERPLATE_MIN_FRAC = 0.01
BOILERPLATE_MAX_CHARS = 200
TRANSFER_REPOS = ("frappe/erpnext", "frappe/frappe", "frappe/helpdesk")
TRANSFER_CLASS = "Documentation"

HTML_COMMENT = re.compile(r"<!--.*?-->", re.S)
HEADING_LINE = re.compile(r"^\s{0,3}#{1,6}\s+\S.*$")
BOLD_ONLY_LINE = re.compile(r"^\s*\*\*[^*\n]{1,100}\*\*\s*:?\s*$")
NO_RESPONSE = re.compile(r"^\s*_no response_\s*$", re.I)
CHECKBOX_LINE = re.compile(r"^\s*[-*]\s*\[[ xX]\]\s")
_TAGS = (
    r"bug|bugs|bug report|feature|feature request|feature-request|feat|enhancement|enh|new feature|"
    r"doc|docs|documentation|question|support|help|mnt|maint|api|tst|bld|perf|fix"
)
TITLE_PREFIX = re.compile(
    rf"^\s*(?:\[\s*(?:{_TAGS})\s*\]|\(\s*(?:{_TAGS})\s*\)|(?:{_TAGS})(?:\([^)]*\))?\s*[:\-–|]|"
    r"(?-i:BUG|ENH|DOC|DOCS|FEA|FEAT|MNT|MAINT|TST|BLD|PERF|API)\b)\s*",
    re.I,
)
TOKEN = re.compile(r"[^\W\d_]\w+")
FENCE = re.compile(r"^\s*(?:[-*+]\s+|\d+[.)]\s+)?(`{3,}|~{3,})")


def norm_line(line: str) -> str:
    return re.sub(r"\s+", " ", line.strip().lower())


def strip_title_prefix(title: str) -> tuple[str, str]:
    removed = []
    t = title or ""
    while True:
        m = TITLE_PREFIX.match(t)
        if not m or not m.group(0).strip():
            break
        removed.append(m.group(0).strip())
        t = t[m.end():]
    return t.strip(), " ".join(removed)


def structural_clean(body: str) -> tuple[list[tuple[str, bool]], Counter]:
    """Drop template structure; return (line, inside_code_fence) pairs and counts."""
    stats: Counter = Counter()
    text = body or ""
    n_comments = len(HTML_COMMENT.findall(text))
    stats["html_comments"] += n_comments
    text = HTML_COMMENT.sub("", text)
    kept: list[tuple[str, bool]] = []
    fence = ""
    for line in text.replace("\r\n", "\n").split("\n"):
        m = FENCE.match(line)
        if fence:
            kept.append((line, True))
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence) and not line[m.end():].strip():
                fence = ""
        elif m:
            fence = m.group(1)
            kept.append((line, True))
        elif HEADING_LINE.match(line):
            stats["headings"] += 1
        elif BOLD_ONLY_LINE.match(line):
            stats["bold_label_lines"] += 1
        elif NO_RESPONSE.match(line):
            stats["no_response"] += 1
        elif CHECKBOX_LINE.match(line):
            stats["checkbox_lines"] += 1
        else:
            kept.append((line, False))
    return kept, stats


def boilerplate_lines(docs_lines: Iterable[list[tuple[str, bool]]]) -> set[str]:
    """Prose lines repeated across many issues of one repo (label-free template detection).

    Lines inside code fences (tracebacks, code) are user content and never count.
    """
    docs = list(docs_lines)
    df: Counter = Counter()
    for lines in docs:
        df.update({norm_line(x) for x, code in lines if x.strip() and not code})
    need = max(BOILERPLATE_MIN_DOCS, int(BOILERPLATE_MIN_FRAC * len(docs)))
    return {ln for ln, n in df.items() if n >= need and len(ln) <= BOILERPLATE_MAX_CHARS and re.search(r"[a-z]", ln)}


def finish_body(lines: list[tuple[str, bool]], boiler: set[str]) -> tuple[str, int]:
    out, removed = [], 0
    for x, code in lines:
        if not code and x.strip() and norm_line(x) in boiler:
            removed += 1
        else:
            out.append(x.rstrip())
    body = re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()
    return body, removed


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class UnionFind:
    def __init__(self, n: int):
        self.p = list(range(n))

    def find(self, i: int) -> int:
        while self.p[i] != i:
            self.p[i] = self.p[self.p[i]]
            i = self.p[i]
        return i

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[max(ra, rb)] = min(ra, rb)


def near_duplicate_pairs(texts: list[str], threshold: float = NEAR_DUP_COSINE) -> list[tuple[int, int, float]]:
    from sklearn.feature_extraction.text import TfidfVectorizer

    x = TfidfVectorizer(sublinear_tf=True, min_df=1, ngram_range=(1, 1), token_pattern=r"(?u)\b\w\w+\b").fit_transform(texts)
    pairs = []
    for start in range(0, x.shape[0], 1000):
        sims = (x[start:start + 1000] @ x.T).tocoo()
        for i, j, v in zip(sims.row, sims.col, sims.data):
            gi = start + int(i)
            if gi < j and v >= threshold:
                pairs.append((gi, int(j), float(v)))
    return pairs


def chronological_split(groups: list[dict[str, Any]], per_class: bool) -> dict[int, str]:
    """Assign each group to train/val/test by earliest creation date (issue-count quantiles)."""
    out: dict[int, str] = {}
    buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for g in groups:
        buckets[g["cls"] if per_class else "all"].append(g)
    for items in buckets.values():
        items.sort(key=lambda g: (g["date"], g["gid"]))
        total = sum(g["size"] for g in items)
        seen = 0
        for g in items:
            frac = seen / total
            out[g["gid"]] = "train" if frac < SPLIT[0] else "val" if frac < SPLIT[0] + SPLIT[1] else "test"
            seen += g["size"]
    return out


def split_counts(rows: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    c: dict[str, Counter] = defaultdict(Counter)
    for r in rows:
        if r["split"]:
            c[r["split"]][r["target"]] += 1
    return {s: {k: c[s].get(k, 0) for k in CLASSES} for s in ("train", "val", "test", "frappe_doc_transfer")}


def enforce_cap(rows: list[dict[str, Any]], cap: int = CAP) -> None:
    """Keep at most ``cap`` eligible issues per repo/class, evenly spaced in creation time."""
    by: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        if not r["excluded"]:
            by[(r["repo"], r["target"])].append(r)
    for rs in by.values():
        if len(rs) <= cap:
            continue
        rs.sort(key=lambda r: (r["created_at"], r["number"]))
        keep = {round(i * (len(rs) - 1) / (cap - 1)) for i in range(cap)}
        for i, r in enumerate(rs):
            if i not in keep:
                r["excluded"] = "over_cap_time_spaced_downsample"


def load_raw() -> list[dict[str, Any]]:
    with gzip.open(RAW_DIR / "issues.jsonl.gz", "rt", encoding="utf-8") as fh:
        return [json.loads(line) for line in fh]


def build(raw: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    lo, hi = WINDOW
    seen: dict[tuple[str, int], dict[str, Any]] = {}
    rows: list[dict[str, Any]] = []
    for it in raw:
        if it["kind"] != "class":
            continue
        key = (it["repo"], it["number"])
        if key in seen:
            seen[key]["excluded"] = "returned_by_two_class_queries"
            continue
        strict = classify_labels([{"name": n} for n in it["labels"]])["strict"]
        found = sorted(c for c, names in strict.items() if names)
        excluded = None
        if found != [it["class"]]:
            excluded = "strict_label_conflict"
        elif it.get("user_type") == "Bot":
            excluded = "bot_author"
        elif not (lo <= it["created_at"][:10] <= hi):
            excluded = "outside_window"
        row = {**it, "target": it["class"], "excluded": excluded}
        seen[key] = row
        rows.append(row)

    enforce_cap(rows)
    by_repo: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        r["_lines"], r["_stats"] = structural_clean(r["body"])
        by_repo[r["repo"]].append(r)
    boiler = {repo: boilerplate_lines(r["_lines"] for r in rs if not r["excluded"]) for repo, rs in by_repo.items()}
    for r in rows:
        r["title_clean"], r["title_prefix_removed"] = strip_title_prefix(r["title"])
        r["body_clean"], n_boiler = finish_body(r.pop("_lines"), boiler[r["repo"]])
        r["clean_stats"] = {**r.pop("_stats"), "boilerplate_lines": n_boiler}
        r["text_clean"] = (r["title_clean"] + "\n\n" + r["body_clean"]).strip()
        if not r["excluded"] and len(TOKEN.findall(r["text_clean"])) < MIN_TOKENS:
            r["excluded"] = "empty_after_cleaning"

    kept = [r for r in rows if not r["excluded"]]
    uf = UnionFind(len(kept))
    exact: dict[str, int] = {}
    n_exact = 0
    for i, r in enumerate(kept):
        h = sha(re.sub(r"\s+", " ", r["text_clean"].lower()))
        if h in exact:
            uf.union(exact[h], i)
            n_exact += 1
        else:
            exact[h] = i
    near = near_duplicate_pairs([r["text_clean"] for r in kept])
    for i, j, _ in near:
        uf.union(i, j)
    index = {(r["repo"], r["number"]): i for i, r in enumerate(kept)}
    dup_ref = re.compile(r"duplicate\s+of\s+#(\d+)", re.I)
    n_ref = 0
    for i, r in enumerate(kept):
        for num in dup_ref.findall((r["title"] or "") + "\n" + (r["body"] or "")):
            j = index.get((r["repo"], int(num)))
            if j is not None and j != i:
                uf.union(i, j)
                n_ref += 1

    members: dict[int, list[int]] = defaultdict(list)
    for i in range(len(kept)):
        members[uf.find(i)].append(i)
    groups = []
    for gid, idx in members.items():
        rs = [kept[i] for i in idx]
        for r in rs:
            r["group_id"], r["group_size"] = gid, len(rs)
        transfer = any(r["repo"] in TRANSFER_REPOS and r["target"] == TRANSFER_CLASS for r in rs)
        cls = Counter(r["target"] for r in sorted(rs, key=lambda r: r["created_at"])).most_common(1)[0][0]
        groups.append({"gid": gid, "size": len(rs), "date": min(r["created_at"] for r in rs), "cls": cls, "transfer": transfer, "mixed": len({r["target"] for r in rs}) > 1})

    split_groups = [g for g in groups if not g["transfer"]]
    assign = chronological_split(split_groups, per_class=False)
    for r in rows:
        r["split"] = None
    for r in kept:
        r["split"] = assign.get(r["group_id"], "frappe_doc_transfer")
    global_counts = split_counts(kept)
    protocol = "global_time_cutoff"
    if any(global_counts[s][c] < MIN_EVAL_PER_CLASS for s in ("val", "test") for c in CLASSES):
        protocol = "per_class_chronological"
        assign = chronological_split(split_groups, per_class=True)
        for r in kept:
            r["split"] = assign.get(r["group_id"], "frappe_doc_transfer")
    cutoffs = {}
    for s in ("train", "val", "test"):
        dates = sorted(r["created_at"] for r in kept if r["split"] == s)
        cutoffs[s] = [dates[0], dates[-1]] if dates else None
    for r in rows:
        r["sha256_original"] = sha((r["title"] or "") + "\n\n" + (r["body"] or ""))
        r["sha256_clean"] = sha(r["text_clean"])

    info = {
        "boilerplate_lines": {repo: sorted(v) for repo, v in boiler.items()},
        "exact_duplicate_unions": n_exact,
        "near_duplicate_pairs": len(near),
        "near_duplicate_examples": [
            {"a": f"{kept[i]['repo']}#{kept[i]['number']}", "b": f"{kept[j]['repo']}#{kept[j]['number']}", "cosine": round(v, 3), "same_class": kept[i]["target"] == kept[j]["target"]}
            for i, j, v in sorted(near, key=lambda t: -t[2])[:15]
        ],
        "duplicate_reference_unions": n_ref,
        "groups": len(groups),
        "multi_issue_groups": sum(g["size"] > 1 for g in groups),
        "mixed_class_groups": sum(g["mixed"] for g in groups),
        "protocol": protocol,
        "global_cutoff_counts": global_counts,
        "split_date_ranges": cutoffs,
    }
    return rows, info


def summarise(rows: list[dict[str, Any]], info: dict[str, Any], log: dict[str, Any]) -> dict[str, Any]:
    in_window: dict[str, dict[str, int | None]] = defaultdict(dict)
    incomplete = []
    for q in log["queries"]:
        if q["kind"] != "class":
            continue
        cur = in_window[q["repo"]].get(q["class"], 0)
        if q["total_count"] is None or cur is None:
            in_window[q["repo"]][q["class"]] = None
        else:
            in_window[q["repo"]][q["class"]] = cur + q["total_count"]
        if q["incomplete_results"] or q["errors"]:
            incomplete.append(q["qid"])
    kept = [r for r in rows if not r["excluded"]]
    per_repo = defaultdict(Counter)
    for r in kept:
        per_repo[r["repo"]][r["target"]] += 1
    split_repo: dict[str, dict[str, Counter]] = defaultdict(lambda: defaultdict(Counter))
    for r in kept:
        split_repo[r["split"]][r["repo"]][r["target"]] += 1
    return {
        "version": VERSION,
        "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "window": WINDOW,
        "cap_per_repo_class": CAP,
        "sources": "GitHub REST Search API, read-only; queries and totals in docs/phase1/fetch_log.json",
        "strict_label_mapping": {
            repo: classify_labels([{"name": n} for n in sorted({lab for r in rows if r["repo"] == repo for lab in r["labels"]})])["strict"]
            for repo in sorted({r["repo"] for r in rows})
        },
        "exact_in_window_counts": in_window,
        "incomplete_count_queries": incomplete,
        "fetched_records": len(rows),
        "exclusions": dict(Counter(r["excluded"] for r in rows if r["excluded"])),
        "kept_per_repo_class": {k: dict(v) for k, v in per_repo.items()},
        "split_counts": split_counts(kept),
        "split_counts_by_repo": {s: {repo: dict(c) for repo, c in v.items()} for s, v in split_repo.items()},
        "dedup_and_split": info | {"boilerplate_lines": {k: len(v) for k, v in info["boilerplate_lines"].items()}},
        "cleaning_rules": [
            "remove HTML comments",
            "remove Markdown heading lines (template section headings)",
            "remove bold-only label lines, '_No response_' and task-list checkbox lines",
            f"remove prose lines (outside code fences) repeated in >= max({BOILERPLATE_MIN_DOCS}, {BOILERPLATE_MIN_FRAC:.0%} of) issues of the same repo (label-free)",
            "strip target-revealing title prefixes ([Bug], Feature Request:, ENH, DOC, ...)",
            "original title/body kept unchanged; cleaned text stored separately",
        ],
        "feature_policy": "Model inputs: title_clean + body_clean only. Labels are targets only. Comments, assignees, closed_at, state and reactions are never inputs.",
        "raw_inputs": {
            str((RAW_DIR / n).relative_to(ROOT)): hashlib.sha256((RAW_DIR / n).read_bytes()).hexdigest()
            for n in ("issues.jsonl.gz", "comments.jsonl.gz") if (RAW_DIR / n).exists()
        },
        "dataset_file": {"path": str(DATASET.relative_to(ROOT)), "committed": False},
    }


def write(rows: list[dict[str, Any]], manifest: dict[str, Any], info: dict[str, Any]) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    cols = ["repo", "number", "html_url", "created_at", "labels", "target", "excluded", "split", "group_id", "group_size", "title_prefix_removed", "sha256_original", "sha256_clean"]
    with open(OUT_DIR / "issues.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(cols)
        for r in sorted(rows, key=lambda r: (r["repo"], r["number"])):
            w.writerow([";".join(r[c]) if c == "labels" else ("" if r.get(c) is None else r.get(c)) for c in cols])
    keep = ["repo", "number", "html_url", "created_at", "labels", "target", "excluded", "split", "group_id", "group_size", "user_type", "title", "body", "title_clean", "body_clean", "text_clean", "title_prefix_removed", "clean_stats", "sha256_original", "sha256_clean"]
    with open(DATASET, "wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as gz:
        for r in rows:
            gz.write((json.dumps({k: r.get(k) for k in keep}) + "\n").encode("utf-8"))
    manifest["dataset_file"]["sha256"] = hashlib.sha256(DATASET.read_bytes()).hexdigest()
    manifest["issues_csv_sha256"] = hashlib.sha256((OUT_DIR / "issues.csv").read_bytes()).hexdigest()
    (OUT_DIR / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n")
    LEAKAGE_JSON.parent.mkdir(parents=True, exist_ok=True)
    LEAKAGE_JSON.write_text(json.dumps(leakage_audit(rows, info), indent=1) + "\n")


def leakage_audit(rows: list[dict[str, Any]], info: dict[str, Any]) -> dict[str, Any]:
    kept = [r for r in rows if not r["excluded"]]
    by = defaultdict(list)
    for r in kept:
        by[(r["repo"], r["target"])].append(r)
    class_word = re.compile(r"\b(bug|feature request|enhancement|documentation|question)\b", re.I)
    per = {}
    for (repo, cls), rs in sorted(by.items()):
        n = len(rs)
        per[f"{repo}|{cls}"] = {
            "n": n,
            "title_prefix_removed": sum(bool(r["title_prefix_removed"]) for r in rs),
            "had_headings": sum(r["clean_stats"].get("headings", 0) > 0 for r in rs),
            "had_boilerplate_lines": sum(r["clean_stats"].get("boilerplate_lines", 0) > 0 for r in rs),
            "original_class_word_in_title": sum(bool(class_word.search(r["title"] or "")) for r in rs),
            "clean_class_word_in_title": sum(bool(class_word.search(r["title_clean"])) for r in rs),
            "clean_residual_headings_outside_code": sum(structural_clean(r["body_clean"])[1]["headings"] > 0 for r in rs),
            "clean_hash_lines_inside_code": sum(any(c and HEADING_LINE.match(x) for x, c in structural_clean(r["body_clean"])[0]) for r in rs),
            "empty_clean_body": sum(not r["body_clean"] for r in rs),
        }
    prefixes = Counter(r["title_prefix_removed"].lower() for r in kept if r["title_prefix_removed"])
    return {
        "per_repo_class": per,
        "title_prefixes_removed_top": prefixes.most_common(30),
        "boilerplate_lines_by_repo": info["boilerplate_lines"],
        "notes": [
            "Bodies come from the Search API at fetch time: they are the current body, which may have been edited after creation. GitHub REST does not expose the creation-time body.",
            "Class words left in cleaned titles are user wording, not template text; they are kept and reported.",
        ],
    }


def main() -> int:
    raw = load_raw()
    log = json.loads(LOG_JSON.read_text())
    rows, info = build(raw)
    manifest = summarise(rows, info, log)
    write(rows, manifest, info)
    print(json.dumps({k: manifest[k] for k in ("fetched_records", "exclusions", "kept_per_repo_class", "split_counts")}, indent=1))
    print("protocol:", info["protocol"], "groups:", info["groups"], "near pairs:", info["near_duplicate_pairs"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
