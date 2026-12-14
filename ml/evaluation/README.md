# Model evaluation

Classification metrics are produced by `ml/training/baselines.py`. `duplicate_feasibility.py` mines duplicate references and writes an unreviewed candidate sheet to `ml/data/snapshots/<version>/duplicate_candidates.csv`. Comments are used only for evaluation ground truth, never as classifier inputs.
