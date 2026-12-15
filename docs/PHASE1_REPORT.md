# Phase 1 — Dataset construction and baselines

**Owner review (2026-12-15): accepted.** Question/Support is kept as a separate class, but its predictions go to human review. Documentation is kept, with a domain-shift warning. The snapshot is preserved. Duplicate retrieval is limited to the 14 candidates plus a small manually verified set.

Scope (owner decision, 2026-12-15): dataset construction and baseline preparation only. No frontend, production GitHub integration or model optimisation. Every number below comes from the committed evidence files:

| Evidence | Content |
| --- | --- |
| `docs/phase1/fetch_log.json` | every API call, query string, `total_count`, `incomplete_results` |
| `ml/data/snapshots/v1/manifest.json` | versioned manifest: window, mapping, exact counts, exclusions, splits, cleaning rules, file hashes |
| `ml/data/snapshots/v1/issues.csv` | one row per fetched issue: URL, labels, target, split, group, exclusion reason, SHA-256 of original and cleaned text |
| `docs/phase1/leakage_audit.json` | cleaning and leakage counts per repo/class |
| `docs/phase1/baseline_metrics.json` | all metrics, CIs, confusion matrices, calibration, abstention, shortcut diagnostics |
| `docs/phase1/duplicate_feasibility.json`, `ml/data/snapshots/v1/duplicate_candidates.csv` | duplicate references and the review sheet |

Reproduce: `python ml/data/fetch_snapshot.py --max-calls 150` → `python ml/data/prepare_dataset.py` → `python ml/training/baselines.py` → `python ml/evaluation/duplicate_feasibility.py`. Issue text (`ml/data/raw/snapshot_v1/*.jsonl.gz`) stays gitignored, as the repo's `.gitignore` requires; the committed hashes detect drift on refetch. The fetch refuses to overwrite an existing raw snapshot unless `--overwrite` is passed, and the dataset gzip is written with a fixed timestamp so rebuilding gives the same hash. The dataset file hash is in `manifest.json`.

**Reproducibility from saved raw records (verified):**
- `manifest.json` → `raw_inputs` records the SHA-256 of the saved `issues.jsonl.gz` (e6faeda4…) and `comments.jsonl.gz` (c8239a15…).
- Re-running `prepare_dataset.py` on those files rebuilds `dataset.jsonl.gz` with the same SHA-256 (e5f8f219…), including the 1,000 cap.
- A *refetch* would not reproduce v1. The fetch cap defect (below) is fixed, so a new fetch would choose different top-up pages, and GitHub data changes over time. v1 is therefore defined by the saved raw files, which are kept off Git and must not be overwritten.

## 1. Snapshot and manifest

- **API:** 150 of 150 calls (1 rate-limit preflight, 113 Search pages, 36 comment fetches), all HTTP 200, 0 retries, 0 `incomplete_results`. The cap was not raised. 30 optional top-up pages did not fit (listed in `fetch_log.json` → `skipped`).
- **Window:** issues created 2015-07-01 to 2026-12-14. Strict mapping as in `docs/DATASET_AUDIT.md` §3; each record's labels are re-checked and must map to exactly one class.
- **Sampling:** classes above 1,000 issues were fetched as the first page (100 newest) of 10 equal creation-date slices, so the sample spans the window. Sum of slice `total_count` = exact in-window count.
- **Cap:** a top-up ordering defect overshot three classes (erpnext Feature 1,155; frappe Bug 1,421; frappe Feature 1,131 fetched). The fetch code is fixed (cap re-checked before every top-up page, tested); the fetch was not rerun. `prepare_dataset.py` enforces the cap by keeping 1,000 issues evenly spaced in creation time; the rest are excluded as `over_cap_time_spaced_downsample` (707).

| Repo | Class | Exact in window | Fetched | Kept |
| --- | --- | --- | --- | --- |
| frappe/erpnext | Bug | 8,524 | 957 | 957 |
| | Feature Request | 2,932 | 1,155 | 993 |
| | Documentation | 47 | 47 | 37 |
| | Question/Support | 140 | 140 | 138 |
| frappe/frappe | Bug | 4,584 | 1,421 | 1,000 |
| | Feature Request | 1,775 | 1,131 | 998 |
| | Documentation | 19 | 19 | 19 |
| | Question/Support | 0 | — | — |
| frappe/helpdesk | Bug | 362 | 362 | 362 |
| | Feature Request | 206 | 206 | 204 |
| | Documentation | 1 | 1 | 1 |
| | Question/Support | 3 | 3 | 3 |
| scikit-learn | Bug | 1,931 | 1,000 | 1,000 |
| | Feature Request | 1,553 | 970 | 970 |
| | Documentation | 1,272 | 977 | 975 |
| | Question/Support | 115 | 115 | 115 |

Exclusions (8,504 fetched → 7,772 kept): 707 over cap, 25 `empty_after_cleaning` (fewer than 3 word tokens; mostly title-only issues whose body was only the template). No strict-label conflicts, bot authors or out-of-window records were found. Frappe frappe Question/Support has no strict label, so it was not queried.

**Frappe Documentation:** the owner's 72 is the all-time count. In the window it is 67 (47 + 19 + 1), and 57 remain after cleaning. All 57 are held out as the `frappe_doc_transfer` slice and never trained on.

### Grouping and split

- Exact duplicates (normalised cleaned text, 7 unions) and near duplicates (TF-IDF cosine ≥ 0.85, 37 pairs) are grouped **before** splitting, plus any in-dataset `duplicate of #N` link (0 found). 7,736 groups; 35 have more than one issue. Several groups are the same issue filed in both erpnext and frappe; 1 group mixes classes.
- **Protocol:** a single global time cutoff fails the sufficiency rule (Question/Support would have 1 validation and 5 test issues). So the split is **chronological within each class**: oldest 70% of each class's groups → train, next 15% → val, newest 15% → test. Test dates run from 2020-08-19 to 2026-12-14.

Per-class boundaries (creation dates; a boundary date can appear in two splits because groups are cut by order, not by calendar day):

| Class | Train | Val | Test |
| --- | --- | --- | --- |
| Bug | 2015-07-04 → 2024-08-05 | 2024-08-05 → 2025-10-17 | 2025-10-03 → 2026-12-14 |
| Feature Request | 2015-07-02 → 2024-05-10 | 2024-05-10 → 2025-09-10 | 2025-09-10 → 2026-12-14 |
| Documentation | 2015-10-26 → 2023-05-12 | 2023-05-27 → 2025-01-13 | 2025-01-13 → 2026-12-10 |
| Question/Support | 2015-07-02 → 2020-03-20 | 2020-03-23 → 2020-08-06 | 2020-08-19 → 2026-09-14 |
| Frappe Documentation (transfer) | — | — | 2016-04-20 → 2026-01-09 (held out) |

Limitations of per-class boundaries:
- Each class's test set covers a different period, so test metrics are not a single "train on the past, predict the future" result.
- Class and time are confounded. Question/Support train and validation data end in 2020, while Bug and Feature Request validation data start in 2024, so era words (versions such as `v13`) can help separate classes in validation and test in a way they would not in production.
- The Question/Support validation window is only 4.5 months (39 issues), so the abstention threshold rests on a narrow sample for that class.
- Bug and Feature Request validation/test windows overlap by a few days because their cutoffs are per class.

| Split | Bug | Feature | Docs | Question |
| --- | --- | --- | --- | --- |
| train | 2,323 | 2,216 | 683 | 180 |
| val | 498 | 475 | 146 | 39 |
| test | 498 | 474 | 146 | 37 |
| frappe_doc_transfer | — | — | 57 | — |

Documentation in train/val/test is 100% scikit-learn. Question/Support test is 31 scikit-learn, 3 erpnext and 3 helpdesk issues, because erpnext's Question issues are mostly old (134 of 138 in train).

## 2. Cleaning and leakage audit

Model input is `title_clean + body_clean` only. Original title and body are kept unchanged in separate fields.

Rules, in order: remove HTML comments; remove Markdown heading lines, bold-only label lines, `_No response_` and task-list checkbox lines; remove prose lines (outside code fences) repeated in at least max(20, 1%) of a repo's issues (label-free, 42 lines in total, listed in `leakage_audit.json`); strip target-revealing title prefixes (`[Bug]`, `Feature Request:`, `feat:`, uppercase `ENH`/`DOC`/`BUG`, ...). Code-fence content (tracebacks, code) is kept verbatim.

| Check | Result |
| --- | --- |
| Title prefixes removed | 637 issues; top: `bug:` 93, `[bug]` 89, `feat:` 77, `DOC` 65, `[feature request]` 56 |
| Bodies with template headings removed | e.g. erpnext Bug 590/957, scikit-learn Bug 670/1,000, Docs 537/975 |
| Headings left outside code fences | 0 in every repo/class |
| Class words left in cleaned titles | scikit-learn Docs 150/975 ("documentation" in user wording, kept); others ≤ 36 |
| Labels as inputs | none; labels are targets only |
| Comments, assignee, state, closed_at, reactions as inputs | none |
| Cross-split duplicates | prevented by grouping before splitting |

**Limitations:**
- The fetch overshot the cap for 3 classes because top-up pages were planned once and not re-checked (§1). The fix is in the code; v1 applies the cap at preparation time.
- The body is the Search API's current body, which may have been edited after creation. REST does not expose the creation-time body.
- Text written inside HTML comments is removed even when a user typed real content there.
- Boilerplate lines are detected label-free over all kept issues of a repo, including validation/test (it must run before grouping, which needs cleaned text). No labels are used, but this step is transductive.
- The erpnext issue-form answers (Module, install method) are removed as boilerplate lines. Phase 2 can parse them as explicit metadata.

## 3. Baseline evaluation

Features are TF-IDF 1–2 grams fit on train only (78,204 features). C is chosen by validation macro-F1, and the abstention threshold on validation. Test is scored once per final model. 95% CIs: bootstrap (1,000 resamples) for macro-F1 and accuracy, Wilson for slice recalls.

| Model (test, n = 1,155) | Macro-F1 [95% CI] | Accuracy [95% CI] | Val macro-F1 |
| --- | --- | --- | --- |
| Majority class (Bug) | 0.151 [0.143, 0.158] | 0.431 [0.402, 0.460] | 0.150 |
| Logistic Regression, C = 0.3, balanced | 0.606 [0.567, 0.646] | 0.767 [0.743, 0.791] | 0.706 |
| Calibrated LinearSVC, C = 1, sigmoid, 5-fold | 0.613 [0.593, 0.633] | 0.813 [0.791, 0.836] | 0.638 |

Per-class F1 (P / R in brackets):

| Class | Logistic Regression | Calibrated LinearSVC |
| --- | --- | --- |
| Bug | 0.789 (0.82 / 0.76) | 0.834 (0.77 / 0.91) |
| Feature Request | 0.798 (0.79 / 0.81) | 0.830 (0.87 / 0.80) |
| Documentation | 0.705 (0.61 / 0.84) | 0.787 (0.83 / 0.75) |
| Question/Support | 0.130 (0.33 / 0.08) | 0.000 (0.00 / 0.00) |

Confusion matrices (rows = true Bug/Feature/Docs/Question):
- LR: `[[378,83,33,4],[49,383,40,2],[10,14,122,0],[23,6,5,3]]`
- SVC: `[[453,33,12,0],[87,377,9,1],[20,17,109,0],[28,8,1,0]]`

Per repository (test accuracy, Wilson CI; macro-F1 over the classes present):

| Repo | n | LR acc | SVC acc | SVC macro-F1 |
| --- | --- | --- | --- | --- |
| frappe/erpnext | 301 | 0.831 [0.784, 0.869] | 0.850 [0.806, 0.886] | 0.570 |
| frappe/frappe | 369 | 0.829 [0.787, 0.864] | 0.832 [0.790, 0.866] | 0.832 |
| frappe/helpdesk | 122 | 0.797 [0.717, 0.858] | 0.870 [0.799, 0.918] | 0.520 |
| scikit-learn | 363 | 0.642 [0.591, 0.690] | 0.744 [0.697, 0.786] | 0.582 |

**Frappe transfer slices:**

| Slice | n | LR recall [CI] | SVC recall [CI] |
| --- | --- | --- | --- |
| Frappe Documentation (held out) | 57 | 0.105 [0.049, 0.211] | 0.140 [0.073, 0.253] |
| Frappe Question/Support in test | 6 | 0.000 [0.000, 0.390] | 0.000 [0.000, 0.390] |
| All Frappe Question/Support, LR trained without any of them | 141 | 0.000 [0.000, 0.027] | — |

The model mostly labels Frappe Documentation as Feature Request (33 of 57 for LR, 34 for SVC).

**Calibration (test):** LR ECE 0.273, Brier 0.463, log loss 0.866. SVC ECE 0.056, Brier 0.275, log loss 0.526.

**Abstention** (abstain when the top probability is below t, where t is the smallest value at which validation selective accuracy reaches 0.90):

| Model | t | Val coverage / sel. acc | Test coverage / sel. acc / sel. macro-F1 |
| --- | --- | --- | --- |
| LR | 0.45 | 0.645 / 0.914 | 0.553 / 0.845 / 0.657 |
| Calibrated SVC | 0.60 | 0.871 / 0.904 | 0.823 / 0.879 / 0.669 |

The 0.90 validation target is not met on test for either model. The full risk–coverage tables are in the JSON. On the Frappe Documentation slice, SVC abstains on 15 of 57 issues and LR on 42 of 57.

**Repository-identity shortcut diagnostics:**
- A repo-only rule (predict the repo's training-majority class) scores test macro-F1 0.210 [0.195, 0.225], so the models beat repo identity alone.
- Text predicts the repo almost perfectly: 4-repo accuracy 0.874, Frappe vs scikit-learn 0.992.
- The LR Documentation top features are scikit-learn-specific: `scikit`, `learn org`, `scikit learn`, `user guide`, `docstring`, `stable` (96.7–100% of training documents containing them are scikit-learn). Bug's top features include `frappe`, `erpnext` and `v13` (0% scikit-learn).
- **Verdict:** the Documentation class is learned largely as scikit-learn vocabulary. Frappe Documentation recall is 10–14%, while scikit-learn Documentation recall is 75–84%. Question/Support is not learned at all. The four-class model does **not** generalise equally across repositories. Bug and Feature Request work across repos (frappe/frappe macro-F1 0.83).

## 4. Duplicate ground-truth feasibility

| Repo | "duplicate of" hits | with reference in title/body | duplicate-labelled | with reference in fetched comments | reference pairs |
| --- | --- | --- | --- | --- | --- |
| frappe/erpnext | 280 | 2 | 34 | 10 | 12 |
| frappe/frappe | 177 | 0 | 0 | — | 0 |
| frappe/helpdesk | 13 | 0 | 2 | 0 | 0 |
| scikit-learn | 483 | 2 | — | — | 2 |

- The Phase 0 count of 953 "duplicate of" issues is mostly **comment** text: 949 of the 953 hits have no reference in the title or body. Turning them into pairs needs one comments call each, which is about 950 calls and above the approved cap.
- So far there are **14 unreviewed reference pairs** (`duplicate_candidates.csv`, verdict column blank). None has both ends in the classification dataset, so no hard negatives could be generated from it. 0 pairs have been manually reviewed.
- **Verdict:** Precision@5, Recall@5 and MRR are **not yet feasible** on mined links alone (14 queries). They become feasible with (a) the ~100 manually curated pairs, plus (b) either an approved comments budget for the 953 phrase hits or a manually reviewed sample of them.

**Owner scope decision:** do not fetch the ~950 comment candidates. Phase 2 starts from the 14 candidates and a small manually verified set. If too few pairs are verified, retrieval is reported as a prototype with no Precision@5, Recall@5 or MRR claims.

## 5. Urgency

Unchanged. Priority labels cover 0.5–3.8% of Frappe issues (Phase 0). Urgency stays explainable and rules-based, and no supervised priority model was built.

## 6. Recommended Phase 2 scope

1. **Owner decision on Question/Support:** its test F1 is 0–0.13, and Frappe transfer recall is 0/141. Options:
   - Keep it, with abstention routing it to humans.
   - Merge it into an "Other/needs triage" bucket.
   - Collect more labelled Question data, which needs a new repo or an approved API budget.
2. **Documentation:** keep as decided, but report it as scikit-learn-trained. Phase 2 adds repo-token masking (repo names, `scikit-learn.org` and erpnext URLs) and re-measures Frappe Documentation recall as the primary shortcut metric.
3. **Template-stripping ablation** (with vs without), as agreed.
4. **Model:** the calibrated LinearSVC is the default candidate (better calibration and coverage). Tune only on validation; the test set stays frozen.
5. **Duplicates:** curate about 100 positive pairs plus hard negatives from `duplicate_candidates.csv`, and request a budget decision for comment-level mining.
6. **Metadata:** parse the erpnext Module / Version issue-form fields as explicit creation-time metadata, then test them as optional features.
7. **Body edits:** quantify how often the body was edited (GraphQL `userContentEdits`) before claiming creation-time purity.
