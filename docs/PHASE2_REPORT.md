# Phase 2 — Core triage engine

Scope as authorised by the owner on 2026-12-15. No GitHub writes, no new data collection, no frontend changes, and no model optimisation.

## What `POST /triage` returns

Input: `title`, `body`, `repo` (default `frappe/erpnext`, matched case-insensitively) and an optional `issue_number`. The API makes no network calls. `GET /model` returns the artifact metadata, including its known limitations.

| Part | How it works |
| --- | --- |
| `classification` | Calibrated LinearSVC artifact. Returns `category`, `candidate_category`, `confidence`, all four `probabilities`, `review_status`, `review_reasons`, `warnings` and an `explanation`. |
| `urgency` | Keyword rules with points and the matched text as evidence. Gives a `score` from 0 to 100 and a `level`. |
| `missing_information` | Per-class required and recommended fields, checked on the cleaned text and on template headings that have an answer, plus template sections answered `_No response_`. |
| `duplicates` | TF-IDF cosine top-5 within the same repository. Status `prototype_not_evaluated`. |

## 1. Versioned model artifact

- `ml/training/build_artifact.py` retrains the Phase 1 calibrated LinearSVC on the v1 train split. It uses the validation-selected `C=1.0` and threshold `0.60` read from `docs/phase1/baseline_metrics.json`, so nothing is re-tuned.
- The script stops if the rebuilt model differs from Phase 1: same 78,204 features, same validation threshold, and same test macro-F1 (0.6127). It also stops if serving-time cleaning differs from the dataset's `text_clean` on any of the 7,772 kept rows (0 differ).
- Output: `artifacts/triage_model_v1.joblib` (11.7 MB) and `artifacts/triage_model_v1.json`. The JSON holds the SHA-256 of the artifact, the dataset and the manifest, plus library versions, metrics and limitations.
- Rebuilding gives a byte-identical file. The API refuses to load the artifact if its SHA-256 does not match the metadata.
- Cleaning code moved unchanged from `prepare_dataset.py` to `ml/data/cleaning.py`, so training and serving share one implementation. The v1 dataset hash is unchanged (`e5f8f219…`).

## 2–3. Review policy and Question/Support abstention

- `needs_human_review` and `category: null` when:
  - the top class is Question/Support, at any confidence (`question_support_abstention`), or
  - confidence is below 0.60 (`low_confidence`).
- Otherwise the status is `auto_triaged` and `category` is the top class. The top class is always shown as `candidate_category` for the reviewer.
- Warnings, which do not change the status:
  - `documentation_domain_shift`: Documentation predicted for a repository other than scikit-learn.
  - `repository_not_in_training_corpus`: the repository was not in training.
- Validation and test numbers at 0.60 (unchanged from Phase 1):

| Split | Coverage | Selective accuracy |
| --- | --- | --- |
| Validation | 0.871 | 0.904 |
| Test | 0.823 | 0.879 |

- **Question/Support is not learned.** Test F1 is 0.0, and the model finds 0/141 Frappe Question/Support issues when none are in training. The API never assigns this class automatically. Four-class generalisation is **not** demonstrated.
- **Documentation transfer:** recall on the held-out Frappe Documentation issues is 0.14, with a 95% interval of [0.07, 0.25].
- **Explanation:** the top 5 terms by TF-IDF value × class weight, using the mean of the 5 LinearSVC fold models. This approximates the calibrated ensemble; it is not an exact attribution.

## 4. Urgency (rules only)

| Rule | Points |
| --- | --- |
| security | 40 |
| data_loss | 35 |
| financial_integrity | 25 |
| outage_or_crash | 25 |
| blocking | 15 |
| regression | 15 |
| production_impact | 10 |
| error_evidence | 10 |

- Score is the sum of the rules that match, capped at 100.
- Levels: low below 15, medium 15–34, high 35–59, critical 60 and above.
- **Not validated.** Priority labels cover only 0.5–3.8% of Frappe issues, so there is no ground truth to test against.

## 5. Missing information (deterministic)

| Class checked | Required | Recommended |
| --- | --- | --- |
| All | description of at least 10 words after cleaning | — |
| Bug | steps to reproduce; expected vs actual | version; error output or screenshot |
| Feature Request | problem or use case | — |
| Documentation | documentation location | — |
| Question/Support | — | version |

- The checks run against `candidate_category`, even when the issue is routed to review.
- Sections answered `_No response_` are listed as recommended.
- Keyword checks: they confirm a field is mentioned, not that it is correct. Not validated against labelled data.

## 6. Duplicate-retrieval prototype

- `ml/training/build_duplicate_index.py` indexes the 9,301 unique issues in the saved raw snapshot. The index is per-issue text vectors, so it is gitignored like the raw data. Without it, the API returns `index_unavailable`.
- Of the 14 Phase 1 candidate pairs, 0 are manually verified, and 0 have both issues in the snapshot (the referenced older issue was never fetched).
- **So no Precision@5, Recall@5 or MRR is reported.** Measuring them needs human-verified pairs and the referenced issues. Fetching the 14 referenced issues would take 14 read-only calls; this was not done without approval.

## Verification

- API Pytest: 46 passed, covering the response schema, abstention paths, the threshold boundary, input validation, the 503 when no model is available, artifact hash tampering, determinism, the duplicate index, and that there are no mutation routes or network imports.
- ML data tests: 33 passed, including the cleaning-parity test.
- Vitest and the Vite production build pass.
- Memory: a uvicorn process with the model and the duplicate index loaded uses 219 MB RSS after one request, under Render Free's 512 MB.

## Deferred (not authorised in this phase)

- Repo-token masking.
- The template-stripping ablation.
- Module and Version metadata features.
- Body-edit analysis.
- Curating ~100 duplicate pairs.
- Any frontend work.
