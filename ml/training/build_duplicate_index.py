"""Build the duplicate-retrieval prototype index from the saved raw snapshot (offline).

The raw snapshot stays out of Git, but the built index (per-issue TF-IDF vectors,
URLs and vocabulary) is committed so deployments can load it without the raw text.
Rebuilding from snapshot v1 reproduces the committed index. Writes docs/phase2/duplicate_prototype.json with
index coverage of the 14 Phase 1 candidate pairs. No retrieval metrics are
computed: none of the pairs has been manually verified.

Usage:
    python ml/training/build_duplicate_index.py
"""

from __future__ import annotations

import csv
import gzip
import json
import sys
from collections import Counter
from pathlib import Path

import joblib

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api"))
sys.path.insert(0, str(ROOT / "ml" / "data"))

from fetch_snapshot import RAW_DIR  # noqa: E402
from prepare_dataset import LEAKAGE_JSON, OUT_DIR  # noqa: E402
from src.triage.duplicates import INDEX_PATH, NOTE, VERSION, build_index  # noqa: E402

REPORT = ROOT / "docs" / "phase2" / "duplicate_prototype.json"


def main() -> int:
    boiler = json.loads(LEAKAGE_JSON.read_text())["boilerplate_lines_by_repo"]
    with gzip.open(RAW_DIR / "issues.jsonl.gz", "rt", encoding="utf-8") as fh:
        records = [json.loads(line) for line in fh]
    payload = build_index(records, boiler)
    INDEX_PATH.parent.mkdir(exist_ok=True)
    joblib.dump(payload, INDEX_PATH, compress=3)

    indexed = set(zip(payload["repos"].tolist(), payload["numbers"].tolist()))
    with open(OUT_DIR / "duplicate_candidates.csv", newline="", encoding="utf-8") as fh:
        pairs = list(csv.DictReader(fh))
    both = [p for p in pairs if (p["repo"], int(p["issue"])) in indexed and (p["repo"], int(p["other"])) in indexed]
    verified = [p for p in pairs if p["review_verdict"].strip()]
    report = {
        "version": VERSION,
        "index": {"issues": len(payload["urls"]), "per_repo": dict(sorted(Counter(payload["repos"].tolist()).items())), "features": len(payload["vectorizer"].vocabulary_), "source": "ml/data/raw/snapshot_v1/issues.jsonl.gz (all fetched issues, deduplicated)"},
        "candidates": {"total": len(pairs), "manually_verified": len(verified), "both_ends_in_index": len(both), "query_end_in_index": sum((p["repo"], int(p["issue"])) in indexed for p in pairs)},
        "metrics": None,
        "status": NOTE,
    }
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, indent=1) + "\n")
    print(json.dumps(report["index"] | report["candidates"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
