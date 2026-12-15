# Model card — HawkEye triage model `triage-v1`

All numbers are copied from committed files: `artifacts/triage_model_v1.json` and `docs/phase1/baseline_metrics.json`. If a value here disagrees with them, the JSON files are correct.

## Overview

| | |
| --- | --- |
| Task | Classify a GitHub issue into `Bug`, `Feature Request`, `Documentation` or `Question/Support`, with human-review abstention |
| Model | `CalibratedClassifierCV(LinearSVC, method=sigmoid, cv=5)`, `C=1.0`, `class_weight=balanced` |
| Features | TF-IDF 1–2 grams over `title_clean + body_clean`, 78,204 features, fit on train only |
| Artifact | `artifacts/triage_model_v1.joblib`, 11,733,771 bytes, SHA-256 `4647fcd35bb36a5966f1017af06f21a331ff2a1c169513f94e19ca89cc56b638` |
| Runtime | Python 3.11, scikit-learn 1.6.1, NumPy 2.2.6, SciPy 1.15.3, joblib 1.6.0; CPU only |
| Serving | FastAPI `POST /triage`; the API refuses to load the artifact if its SHA-256 does not match the metadata |

## Intended use

- An advisory first pass for maintainers of the four training repositories, mainly `frappe/erpnext`.
- Every output is a suggestion. HawkEye never writes to GitHub: no labels, comments, assignments or closing.
- Not for: automated labelling without review, repositories outside the training set (accuracy unknown), or priority decisions. Urgency is a separate set of keyword rules, not this model.

## Inputs

Only the cleaned issue title and body. Labels are training targets only. Comments, assignees, state, `closed_at` and reactions are never inputs. Cleaning is described in `docs/DATASET_CARD.md`.

## Training data

Snapshot v1 (see `docs/DATASET_CARD.md`): 5,402 train, 1,158 validation and 1,155 test issues. Dataset SHA-256 `e5f8f219aa650b60bf28f230fac4a84ac6fd41986d28a9ee45f5709a5c6a67ca`, manifest SHA-256 `f0ea4bec2c5bb8fd84f600f911dfaefcf00e381cc1a2b50a3fecd6d490d54003`. `C` and the abstention threshold were chosen on validation. The test set was scored once.

## Results (held-out test split, n = 1,155)

| Model | Macro-F1 [95% CI] | Accuracy | ECE | Brier | Log loss |
| --- | --- | --- | --- | --- | --- |
| Majority class | 0.1506 [0.143, 0.158] | 0.4312 | — | — | — |
| Repository identity only | 0.2099 [0.195, 0.225] | 0.3879 | — | — | — |
| Logistic Regression | 0.6057 [0.567, 0.646] | 0.7671 | 0.2728 | 0.4632 | 0.8661 |
| **Calibrated LinearSVC (deployed)** | **0.6127 [0.593, 0.633]** | **0.8130** | **0.0555** | **0.2747** | **0.5260** |

| Class | Precision | Recall | F1 | Support |
| --- | --- | --- | --- | --- |
| Bug | 0.7704 | 0.9096 | 0.8343 | 498 |
| Feature Request | 0.8667 | 0.7954 | 0.8295 | 474 |
| Documentation | 0.8321 | 0.7466 | 0.7870 | 146 |
| Question/Support | 0.0000 | 0.0000 | 0.0000 | 37 |

Test accuracy per repository: erpnext 0.8505 (n = 301), frappe 0.8315 (n = 368), helpdesk 0.8699 (n = 123), scikit-learn 0.7438 (n = 363).

## Abstention (human review)

- **Rule:** if the top probability is below 0.60, no category is given and the issue goes to human review. 0.60 is the smallest grid value with validation selective accuracy ≥ 0.90. It was not tuned on test.
- **Question/Support:** when it is the top class, the issue always goes to review, at any confidence.

| Split | Coverage | Selective accuracy | Selective macro-F1 |
| --- | --- | --- | --- |
| Validation | 0.8713 | 0.9039 | 0.6755 |
| Test | 0.8225 | 0.8789 | 0.6686 |

## Limitations

- **Question/Support is not learned.** Test F1 is 0.0. With Frappe Question/Support issues held out of training, a refit model recalled 0 of 141 (95% CI [0.000, 0.026]).
- **Documentation transfers poorly outside scikit-learn.** All Documentation training issues are from scikit-learn. On 57 held-out Frappe Documentation issues, recall is 0.1404 (95% Wilson CI [0.0729, 0.2532]). Documentation predictions outside scikit-learn carry a domain-shift warning, and the next-action advice asks for manual verification.
- **Repository shortcut.** Text alone identifies the repository with 0.8745 accuracy across the four repositories, so part of the signal is repository identity. Four-class generalisation across repositories is not demonstrated.
- **Class and era are confounded** by the per-class chronological split. For example, Question/Support training data ends in 2020.
- **Explanations are approximate.** The top terms are the mean linear contributions of the 5 LinearSVC fold models, not exact attributions for the calibrated ensemble.
- **Duplicate search is separate and unevaluated.** It is a TF-IDF similarity prototype with 0 manually verified pairs. No Precision@5, Recall@5 or MRR is reported. Its index, `artifacts/duplicate_index_v1.joblib` (9,301 issues, 100,000 features), is committed with SHA-256 `3427f8b383c5f665b5f09774578fe998472e056b90686d9e6bcac17e9241d436`; rebuilding it from snapshot v1 gives an identical vocabulary and matrix.
