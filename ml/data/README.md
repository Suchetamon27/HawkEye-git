# Data preparation

- `audit_repos.py` — Phase 0 feasibility audit (see `docs/DATASET_AUDIT.md`).
- `fetch_snapshot.py` — Phase 1 read-only snapshot fetch (`--max-calls`, default 150). Text goes to the gitignored `ml/data/raw/`.
- `prepare_dataset.py` — offline cleaning, exclusions, duplicate grouping, chronological split and versioned manifest in `snapshots/<version>/`.

Install `ml/requirements.txt` for the preparation, training and evaluation scripts. Results: `docs/PHASE1_REPORT.md`.
