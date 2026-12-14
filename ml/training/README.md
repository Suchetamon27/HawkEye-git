# Model training

`baselines.py` trains the Phase 1 baselines (majority class, Logistic Regression, calibrated LinearSVC) on `title_clean + body_clean` and writes `docs/phase1/baseline_metrics.json`. Hyperparameters and abstention thresholds come from the validation split only. No model artifact is committed.
