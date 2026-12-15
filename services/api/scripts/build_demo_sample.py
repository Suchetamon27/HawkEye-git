"""Build the committed Mode A demo snapshot: newest open frappe/erpnext issues (1 GitHub Search call).

Usage (from services/api): python -m scripts.build_demo_sample [--overwrite]
Each issue records whether it is in the Phase 1 dataset, and which split, so the
demo can flag issues the model was trained or evaluated on.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from src.github_read import search_open_issues

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "data" / "sample" / "erpnext_open_issues_v1.json"
PHASE1 = ROOT / "ml" / "data" / "snapshots" / "v1" / "issues.csv"
REPO, LIMIT = "frappe/erpnext", 30


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--overwrite", action="store_true")
    args = ap.parse_args()
    if OUT.exists() and not args.overwrite:
        print(f"{OUT} exists; pass --overwrite to replace it", file=sys.stderr)
        return 1
    with PHASE1.open(newline="") as f:
        splits = {(r["repo"], int(r["number"])): (r["split"] or r["excluded"] or "excluded") for r in csv.DictReader(f)}
    result = search_open_issues(REPO, LIMIT)
    if result["incomplete_results"]:
        print("GitHub flagged incomplete_results; not writing a snapshot", file=sys.stderr)
        return 1
    for item in result["items"]:
        item["phase1_split"] = splits.get((REPO, item["number"]))
    snapshot = {
        "version": "erpnext-open-v1",
        "repo": REPO,
        "fetched_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": f"GET /search/issues q='repo:{REPO} is:issue is:open' sort=created order=desc per_page={LIMIT} (1 call)",
        "total_open_at_fetch": result["total_open"],
        "note": "Real public issues, stored for an offline demo. Labels are not stored: they are never model inputs. phase1_split is non-null when the issue is in the Phase 1 dataset.",
        "issues": result["items"],
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(snapshot, indent=1, ensure_ascii=False) + "\n")
    print(f"wrote {len(result['items'])} issues to {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
