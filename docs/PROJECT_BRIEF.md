# Project brief

## Problem and scope

HawkEye-git is an open-source GitHub issue auto-triage platform for the
DOOMSNIGHT 2026 ML Sprint. The demo will focus on
[`frappe/erpnext`](https://github.com/frappe/erpnext); optional audited
candidates are `frappe/frappe` and `frappe/helpdesk`.

The planned product will classify issues as Bug Report, Feature Request,
Documentation, or Question/Support; retrieve likely duplicates; provide
explainable priority and urgency scoring; and support human-approved,
read-only triage. The current Phase 0 deliverable is only a monorepo foundation,
web status shell, API health endpoint, documentation, smoke tests, and CI. It
does not access GitHub data or return triage predictions.

## Architecture and cost constraints

| Layer | Stack | Deployment target |
| --- | --- | --- |
| Frontend | React, TypeScript, Vite, Tailwind CSS, shadcn-ready, lucide-react | Vercel Hobby |
| API | Python, FastAPI, scikit-learn | Render Free, 512 MB RAM |
| Text models | TF-IDF + Logistic Regression, calibrated LinearSVC, TF-IDF cosine similarity | CPU only |

The planned deployment is zero-cost. Do not add a database, Docker, GPU
frameworks, or heavy model packages.

## Data and evaluation rules

- Split data chronologically into 70% train, 15% validation, and 15% test.
- Exclude pull request records from training.
- Do not create fake supervised priority labels when historical priority labels
  are unreliable.
- Keep any future GitHub integration read-only and require human approval for
  triage actions.

## Phased plan and acceptance criteria

| Phase | Scope | Acceptance criteria |
| --- | --- | --- |
| 0 — Foundation | Monorepo structure, healthcheck apps, documentation, smoke tests, CI | API health payload is correct; frontend tests and production build pass; no Phase 1–5 feature code is present. |
| 1 — Data audit | Audit candidate repositories and define a reproducible issue-only dataset schema | Data sources and exclusions are documented; no PR records enter training; raw data stays out of Git. |
| 2 — Issue models | Train and evaluate issue-category classification and duplicate retrieval baselines | Chronological split is enforced; results are reported on held-out data; predictions load from versioned artifacts. |
| 3 — Explainable prioritization | Develop urgency and priority signals with clear explanations | No fabricated priority targets; scoring and limitations are explained and evaluated. |
| 4 — Read-only triage experience | Show recommendations with human approval and read-only GitHub access | Integration cannot mutate GitHub issues; approvals and source evidence are visible. |
| 5 — Demo and release | Document deployment, evaluation, limitations, and reproducibility | Demo can be reproduced within the free hosting limits; model and data provenance are documented. |

## Current Phase 0 deliverables

- `apps/web/`: minimal React status shell that checks `GET /health`.
- `services/api/`: FastAPI health route with local Vite CORS origins.
- `ml/`, `data/sample/`, `artifacts/`, and `tests/`: documented placeholders.
- `.github/workflows/ci.yml`: backend tests, frontend tests, and production
  build on pushes and pull requests to `main`.
