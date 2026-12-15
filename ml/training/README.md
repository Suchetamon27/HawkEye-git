# Model training

`baselines.py` trains the Phase 1 baselines (majority class, Logistic Regression, calibrated LinearSVC) on `title_clean + body_clean` and writes `docs/phase1/baseline_metrics.json`. Hyperparameters and abstention thresholds come from the validation split only.

`build_artifact.py` (Phase 2) retrains the selected calibrated LinearSVC with the Phase 1 validation-selected `C` and threshold, checks it reproduces the Phase 1 results, and writes the versioned `artifacts/triage_model_v1.joblib` plus `artifacts/triage_model_v1.json` (hashes, metrics, limitations). The build is byte-reproducible.

`build_duplicate_index.py` (Phase 2) builds the gitignored duplicate-retrieval prototype index from the raw snapshot and writes `docs/phase2/duplicate_prototype.json`.
