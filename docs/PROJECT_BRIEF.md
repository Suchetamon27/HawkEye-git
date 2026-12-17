# Project brief

## Problem and scope

HawkEye-git is an open-source GitHub issue auto-triage platform for the
DOOMSNIGHT 2026 ML Sprint. The demo will focus on
[`frappe/erpnext`](https://github.com/frappe/erpnext); optional audited
candidates are `frappe/frappe` and `frappe/helpdesk`.

The product classifies issues as Bug Report, Feature Request, Documentation, or
Question/Support; retrieves likely duplicates; provides explainable priority and
urgency scoring; and applies GitHub labels and comments **only after a maintainer
approves the specific action**.

*Status: this brief began as a Phase 0 document. Phases 1–5 are now implemented — see
the phase reports, [APPROVED_AUTOMATION_DESIGN.md](APPROVED_AUTOMATION_DESIGN.md),
[API_CONTRACT.md](API_CONTRACT.md), [SECURITY_MODEL.md](SECURITY_MODEL.md) and
[GITHUB_APP_SETUP.md](GITHUB_APP_SETUP.md). The "planned" wording below is kept where
it still describes a rule that has not changed.*

## Architecture and cost constraints

| Layer | Stack | Deployment target |
| --- | --- | --- |
| Frontend | React, TypeScript, Vite, Tailwind CSS, shadcn-ready, lucide-react | Vercel Hobby |
| API | Python, FastAPI, scikit-learn | Render Free, 512 MB RAM |
| Text models | TF-IDF + Logistic Regression, calibrated LinearSVC, TF-IDF cosine similarity | CPU only |

The planned deployment is zero-cost. Do not add Docker, GPU frameworks, or heavy
model packages.

*Revised for Phases 4–5:* a database was added as an explicit requirement for the
audit trail and approval state machine. It stays zero-cost: SQLite (a local file) by
default, PostgreSQL only when `DATABASE_URL` points at one (Render offers a small free
Postgres instance, not provisioned by this repository). No other paid dependency was
introduced.

## Data and evaluation rules

- Split data chronologically into 70% train, 15% validation, and 15% test.
- Exclude pull request records from training.
- Do not create fake supervised priority labels when historical priority labels
  are unreliable.
- Require human approval for every triage action. *Originally "keep GitHub
  integration read-only"; that was superseded by the owner's decision to allow a
  narrow, approval-gated write path. The invariant is now stronger in practice: the
  only writes that exist are a category/priority label and a triage comment, each
  approved per action, re-validated on the server, and audited. Closing, assigning,
  marking duplicate and every other mutation remain impossible by allowlist and by
  GitHub App permission.*
- Never fabricate a priority model: the priority score is a documented weighted
  heuristic (`method: weighted_rules_v1`, `is_ml_model: false`).
- Never claim duplicate retrieval quality until it is measured on a curated set; the
  current curated set has 14 unverified pairs, so nothing is claimed.

## Phased plan and acceptance criteria

| Phase | Scope | Acceptance criteria |
| --- | --- | --- |
| 0 — Foundation | Monorepo structure, healthcheck apps, documentation, smoke tests, CI | API health payload is correct; frontend tests and production build pass; no Phase 1–5 feature code is present. |
| 1 — Data audit | Audit candidate repositories and define a reproducible issue-only dataset schema | Data sources and exclusions are documented; no PR records enter training; raw data stays out of Git. |
| 2 — Issue models | Train and evaluate issue-category classification and duplicate retrieval baselines | Chronological split is enforced; results are reported on held-out data; predictions load from versioned artifacts. |
| 3 — Explainable prioritization | Develop urgency and priority signals with clear explanations | No fabricated priority targets; scoring and limitations are explained. (Priority is a documented weighted heuristic, not a trained model; it is not claimed as evaluated against priority labels, because reliable historical priority labels do not exist in the audited data.) |
| 4 — Approved-automation triage experience | Show recommendations with human approval and approval-gated GitHub writes | No GitHub mutation happens without an explicit per-action maintainer approval; approvals, execution results and source evidence are visible and audited. |
| 5 — Demo and release | Document deployment, evaluation, limitations, and reproducibility | Demo can be reproduced within the free hosting limits; model and data provenance are documented. |

## Current deliverable status

| Phase | State | Where |
| --- | --- | --- |
| 0 — Foundation | done | monorepo, CI, health endpoint, smoke tests |
| 1 — Data audit | done | [PHASE1_REPORT.md](PHASE1_REPORT.md), [DATASET_AUDIT.md](DATASET_AUDIT.md), [DATASET_CARD.md](DATASET_CARD.md) |
| 2 — Issue models | done (frozen artifacts) | [PHASE2_REPORT.md](PHASE2_REPORT.md), [MODEL_CARD.md](MODEL_CARD.md) |
| 3 — Maintainer workspace, read-only GitHub | done | [PHASE3_REPORT.md](PHASE3_REPORT.md) |
| 4 — Intelligence + approved automation | done | [APPROVED_AUTOMATION_DESIGN.md](APPROVED_AUTOMATION_DESIGN.md) |
| 5 — Production readiness | done | [DEPLOYMENT.md](DEPLOYMENT.md), [SECURITY_MODEL.md](SECURITY_MODEL.md), [GITHUB_APP_SETUP.md](GITHUB_APP_SETUP.md), [API_CONTRACT.md](API_CONTRACT.md) |

Unchanged from Phase 0: `.github/workflows/ci.yml` runs backend tests, frontend tests and
the production build.
