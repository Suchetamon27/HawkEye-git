# Dataset card — HawkEye issue snapshot v1

All numbers come from `ml/data/snapshots/v1/manifest.json`, `docs/phase1/fetch_log.json` and `docs/PHASE1_REPORT.md`.

## Summary

| | |
| --- | --- |
| Content | Public GitHub issues (title, body, labels, metadata) from 4 repositories |
| Repositories | `frappe/erpnext`, `frappe/frappe`, `frappe/helpdesk`, `scikit-learn/scikit-learn` |
| Window | issues created 2015-07-01 to 2026-12-14 |
| Source | GitHub REST Search API, read-only: 150 calls, all HTTP 200, 0 `incomplete_results` |
| Size | 8,504 fetched → 7,772 kept |
| Classes | `Bug`, `Feature Request`, `Documentation`, `Question/Support` |
| Dataset file | `ml/data/raw/snapshot_v1/dataset.jsonl.gz` (not in Git), SHA-256 `e5f8f219aa650b60bf28f230fac4a84ac6fd41986d28a9ee45f5709a5c6a67ca` |
| Manifest | `ml/data/snapshots/v1/manifest.json`, SHA-256 `f0ea4bec2c5bb8fd84f600f911dfaefcf00e381cc1a2b50a3fecd6d490d54003` |
| Per-issue index | `ml/data/snapshots/v1/issues.csv`: URL, labels, target, split, group, exclusion reason, SHA-256 of original and cleaned text. No issue text. |

## What is and is not in Git

- Issue text is not committed. The raw files `issues.jsonl.gz` (SHA-256 `e6faeda4…`), `comments.jsonl.gz` (`c8239a15…`) and the built dataset sit under the gitignored `ml/data/raw/snapshot_v1/`. Their hashes are in the manifest.
- Rebuilding from those saved raw files reproduces the dataset hash exactly. A refetch from GitHub would not: issues get edited, and the fixed fetch would choose different pages. v1 is defined by the saved raw files.
- The text belongs to the issue authors on GitHub. This card describes it; the repository does not redistribute it.

## Labels

A strict per-repository mapping from GitHub labels to classes. An issue must map to exactly one class.

| Repository | Bug | Feature Request | Documentation | Question/Support |
| --- | --- | --- | --- | --- |
| frappe/erpnext | `bug` | `Enhancement`, `feature-request` | `documentation` | `question`, `support` |
| frappe/frappe | `bug` | `feature-request` | `documentation` | (none) |
| frappe/helpdesk | `bug` | `enhancement`, `feature` | `documentation` | `question` |
| scikit-learn | `Bug` | `Enhancement`, `New Feature` | `Documentation` | `Question` |

## Sampling and exclusions

- Classes with more than 1,000 in-window issues were sampled as the 100 newest issues from each of 10 equal creation-date slices.
- 707 issues were excluded by the 1,000-per-class cap. A fetch defect overshot three classes; the cap is enforced at preparation by keeping 1,000 issues evenly spaced in time.
- 25 issues were excluded as empty after cleaning (fewer than 3 word tokens).

| Repository | Bug | Feature Request | Documentation | Question/Support |
| --- | --- | --- | --- | --- |
| frappe/erpnext | 957 | 993 | 37 | 138 |
| frappe/frappe | 1,000 | 998 | 19 | — |
| frappe/helpdesk | 362 | 204 | 1 | 3 |
| scikit-learn | 1,000 | 970 | 975 | 115 |

## Cleaning (model input = `title_clean + body_clean`)

1. Remove HTML comments.
2. Remove Markdown heading lines (template section headings).
3. Remove bold-only label lines, `_No response_` and task-list checkbox lines.
4. Remove prose lines outside code fences that repeat in at least max(20, 1%) of a repository's issues. This is label-free but uses all kept issues, including validation and test.
5. Strip target-revealing title prefixes (`[Bug]`, `Feature Request:`, `ENH`, `DOC`, ...).

Original title and body are kept unchanged; code-fence content is kept verbatim.

## Splits

- Exact duplicates and near duplicates (TF-IDF cosine ≥ 0.85) are grouped before splitting: 7,736 groups.
- Each class is split chronologically on its own: oldest 70% train, next 15% validation, newest 15% test.
- All 57 Frappe Documentation issues are held out as a transfer test and never trained on.

| Split | Bug | Feature Request | Documentation | Question/Support |
| --- | --- | --- | --- | --- |
| train | 2,323 | 2,216 | 683 | 180 |
| val | 498 | 475 | 146 | 39 |
| test | 498 | 474 | 146 | 37 |
| frappe_doc_transfer | — | — | 57 | — |

## Known limitations

- **Imbalance:** Documentation in train, validation and test is 100% scikit-learn. Question/Support is small (180 train issues) and mostly from scikit-learn and erpnext.
- **Per-class time windows:** each class's test set covers a different period. Class and era are confounded: Question/Support train and validation data end in 2020.
- **Bodies may have been edited:** they are the current GitHub bodies, not the creation-time text.
- **Comment-only duplicate links:** 949 of 953 "duplicate of" references appear only in comments and were not collected. The 14 candidate pairs in `duplicate_candidates.csv` are not manually verified.
- **Demo snapshot:** `data/sample/erpnext_open_issues_v1.json` (30 open erpnext issues, no labels) is a separate demo file and is not part of v1. 24 of its issues are in the v1 test split.
