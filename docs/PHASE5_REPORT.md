# Phase 4 & 5 report — triage intelligence, approved automation, production readiness

What was built on top of the frozen Phase 1–3 baseline, what was verified, and what is deliberately
left out.

## Baseline preserved

| Thing | State |
| --- | --- |
| Calibrated LinearSVC pipeline, threshold 0.60, abstention policy | unchanged; `/model/metrics` still reports `calibrated_linear_svc` |
| `artifacts/triage_model_v1.joblib` (`4647fcd3…c56b638`), `duplicate_index_v1.joblib` (`3427f8b3…41d436`) | untouched; hash checked on load |
| Dataset (`e5f8f219…`) and manifest (`f0ea4bec…`) | untouched |
| Split protocol, evaluation evidence | untouched; Model Evidence page reads `/model/metrics` |
| Pre-existing routes `/triage`, `/model`, `/model/metrics`, `/health`, `/github/issue`, `/github/repo-issues`, `/demo/issues` | same paths, same methods, same response keys; the original tests still pin them |
| `GET /health` | not modified — the automation work never touches it |

Nothing was retrained. No metric was recomputed or restated as a new result.

## Phase 4 — intelligence layer

| Piece | Where | Claim discipline |
| --- | --- | --- |
| Weighted priority `P = 0.35S + 0.30I + 0.20U + 0.15B` on normalised 0–1 components | `src/triage/priority.py` | `METHOD = "weighted_rules_v1"`, `IS_ML_MODEL = False`; every component returns the rule and the matched text; thresholds ≥70 critical, ≥50 high, ≥30 medium. **Not** claimed to be a trained model, and not claimed to be validated against priority labels (the audited data has none reliable). |
| Urgency | existing rules engine | reported separately as 0–100; it is one input to the 0.20 weight, never merged with the classifier's confidence |
| Category-specific completeness checks + clarification questions | `src/triage/clarification.py` | extends the existing detector; questions are deterministic templates per missing field |
| Duplicate candidates | existing TF-IDF cosine index | top-3, repository-filtered, with cosine scores and links; `metrics: null` remains; **never** auto-closes or marks duplicate |
| Optional LLM prose | `src/automation/llm.py` | off by default (`LLM_API_KEY` unset); when on, only summary text, schema-validated, no classify/priority/approve ability; prompt-injected text in an issue body has no path to the executor |
| Enriched `/triage` response | `src/main.py` | additive keys only (`priority`, `clarification_questions`, `automation`) |

Priority and urgency are also shown on the Issue Analyzer, in the Queue detail panel and in the
Approvals panel, always labelled as a heuristic.

## Phase 4 — approved automation

| Piece | Where |
| --- | --- |
| Webhook verification, dedupe, event filter | `src/automation/webhook.py` |
| Issue upsert, triage, proposal creation | `src/automation/processor.py` |
| Action construction with the allowlist and real-label validation | `src/automation/proposals.py`, `labels.py` |
| Approval state machine (9 states, terminal rejections) | `src/automation/approvals.py` |
| Preflight + execution + idempotency | `src/automation/executor.py` |
| GitHub App JWT, installation tokens, read + write clients | `src/automation/github_app.py` |
| Maintainer auth, CSRF, origin, OAuth | `src/automation/auth.py` |
| Append-only audit with redaction | `src/automation/audit.py` |
| Read models (dashboard, queue, activity, approvals) | `src/automation/dashboard.py` |
| Persistence | `src/persistence/` + `migrations/versions/0001_initial.py` |

Design detail: [APPROVED_AUTOMATION_DESIGN.md](APPROVED_AUTOMATION_DESIGN.md). Security controls and
threat table: [SECURITY_MODEL.md](SECURITY_MODEL.md). Every route and payload:
[API_CONTRACT.md](API_CONTRACT.md).

## Phase 3 — frontend (extended in this change)

The existing React app kept its identity and gained: Overview, Triage Queue (server-backed, with
search plus category / priority / confidence-withheld / duplicate / approval filters and a detail
panel), Approvals (per-action selection, edit, remove, approve, reject, revoke, execute, execution
result, feedback), Activity (audit trail + webhook deliveries), an enhanced Issue Analyzer (priority
card and advisory actions), and a maintainer sign-in gate. The Phase 3 snapshot/live queue is
preserved verbatim as `views/DemoQueue.tsx` and is still routed.

## Phase 5 — production readiness

| Item | State |
| --- | --- |
| SQLAlchemy + Alembic migrations | `0001_initial.py` creates all eight tables (+`maintainer_feedback`); SQLite default, PostgreSQL opt-in |
| `requirements.txt` | adds `SQLAlchemy==2.1.10`, `alembic==1.20.1`, `PyJWT[crypto]==2.15.1` (verified on Python 3.11 and 3.13 by the test run below); `psycopg` left optional and documented |
| `.env.example` | every variable, annotated, with the security notes; no secret has a `VITE_` prefix |
| Docs | `README.md`, `PROJECT_BRIEF.md`, `DEPLOYMENT.md`, `PHASE3_REPORT.md`, `PHASE5_REPORT.md`, `APPROVED_AUTOMATION_DESIGN.md`, `API_CONTRACT.md`, `SECURITY_MODEL.md`, `GITHUB_APP_SETUP.md` |
| `render.yaml` | keeps the existing service; the new variables are documented in `DEPLOYMENT.md` and `.env.example` rather than pre-filled, because none of them can be defaulted safely |

## Test execution report

Run from the repository root on this branch (`feat/approved-github-triage`):

```text
cd services/api && python -m pytest -q
196 passed, 1 warning in 11.90s (Python 3.13); 196 passed in 19.36s (Python 3.11, the CI runtime)

cd apps/web && npm test        # also verified on Node 24.24 (the CI runtime): 46 passed
9 test files, 46 tests passed
cd apps/web && npm run build
tsc --noEmit clean; vite build ok (dist/assets/index-*.js 293 kB, gzip 86 kB)

python -m pytest ml/data/tests -q
37 passed
```

The single backend warning is the pre-existing scikit-learn/joblib warning emitted on model load; it
predates this change.

### Backend suites (196 tests)

| Suite | Focus |
| --- | --- |
| `test_webhook.py` | valid/invalid/missing signature, wrong scheme, size cap, delivery dedupe, PR events rejected, other events/actions ignored, private repo, installation allowlist |
| `test_auth.py` | session signing/expiry/tamper, allowlist, repo scoping, CSRF, origin check, dev login on/off, OAuth configuration errors, logout |
| `test_session_transport.py` | bearer works without a cookie, bearer still needs CSRF, invalid bearer is 401 |
| `test_approvals.py` | every state transition, terminal states, expiry, rejected-can-never-execute, edit/remove action, last action cannot be removed, repo permission |
| `test_executor.py` | preflight order, action allowlist, payload validation, stale issue, idempotency/double execution, GitHub failure recorded, partial execution, dry run, label already present |
| `test_intelligence.py` | priority weights, component scores, thresholds, explanations, evidence, clarification questions, `is_ml_model is False` |
| `test_persistence.py` | table creation from the migration, uniqueness constraints, SQLite/PostgreSQL URL handling, audit ordering and redaction |
| `test_dependencies.py` | every third-party import in `src/` is declared in `requirements.txt` (a missing `PyJWT` once passed local runs and broke CI) |
| `test_mvp_acceptance.py` | the 15-step Definition-of-Done walkthrough end to end: webhook → triage → proposal → approval → execute → replay (`duplicate`, no second write) → audit → dashboard → `/model/metrics` unchanged |
| pre-existing suites | `/health`, `/model`, `/triage`, GitHub read endpoints, demo snapshot, model lifecycle (unchanged, all still passing) |

GitHub is mocked everywhere: in-test doubles for the write client; no live GitHub call is made by
any test.

### Frontend suites (46 tests)

| Suite | Focus |
| --- | --- |
| `App.test.tsx`, `views/Analyzer.test.tsx`, `views/Evidence.test.tsx`, `views/Queue.test.tsx`, `api.test.ts`, `nextAction.test.ts` | pre-existing, still passing |
| `views/Approvals.test.tsx` (9) | per-action selection and its disable state, approve request body + CSRF header, reject removes the execute path, execute shows the GitHub result, failed execution shows its error, API error is not treated as success, no CSRF → no request, edit comment, deep link preselect |
| `views/QueueFilters.test.tsx` (8) | priority/score/explanation rendering, accumulating server-side filters, approval-state filter incl. `none` and `all`, search trimming, empty-vs-no-match messages, retryable API error, duplicate disclaimer, withheld classification |
| `views/OverviewActivity.test.tsx` (8) | every figure from the API payload, navigation, error instead of zeros, audit list order/actor/payload detail, event-type filter, webhook delivery signature status, auth gate for maintainer pages, snapshot queue still reachable |

Writing the Approvals tests found and fixed one real bug: a background list refresh used to reset the
detail panel and wipe the execution result that only the execute response carries.

### Found by running the API for real (not by the test doubles)

The mocked suite could not catch these because the doubles accept any arguments. All are fixed with
regression tests:

| Defect | Symptom | Fix |
| --- | --- | --- |
| `_app_client_factory` returned a one-argument lambda while the executor called it with `(installation_id, session)` | `POST /approvals/{id}/execute` returned **HTTP 500** (`TypeError`) on any real execution | factory accepts both arguments; the executor's client builder tolerates one-argument doubles and `*args` |
| No App credentials produced a 500 instead of an explanation | maintainer saw a crash, not a reason | `409 github_app_not_configured` before any client is built; proposal keeps its state |
| `EXECUTOR_DRY_RUN=1` failed at the preflight GitHub re-read (needs a signed JWT) before reaching the dry-run branch | the documented demo mode did not work without credentials | dry run skips client construction and the live re-read; verified live to reach `EXECUTED` |
| `capabilities.persistent_database` was `bool(DATABASE_URL)` | reported `false` for a working local SQLite deployment | probes whether storage is usable |
| A refused execute left no audit row | audit trail showed no attempt | `approval.execute_refused` event with the code and unchanged state |
| `PyJWT` was imported by `github_app.py` but never declared in `requirements.txt` | CI's clean install failed at import (`ModuleNotFoundError: No module named 'jwt'`); local runs passed only because the package happened to be installed | `PyJWT[crypto]==2.15.1` declared; `test_dependencies.py` fails on any undeclared third-party import |
| A frontend test stubbed `/demo/issues` with a flat object while the real payload nests `snapshot` | `DemoQueue` crashed on `snapshot.repo` when the fetch resolved first (surfaced on Node 24 in CI) | stub matches the real shape, `DemoQueue` guards `data?.snapshot`, and the test now waits for the fetch and asserts on the rendered payload |

Both suites were then re-run on the runtimes CI actually uses — Python 3.11 (installed via `uv`) and
Node 24 — with the same results: 196 backend, 37 ml, 46 frontend.

No ML numbers were regenerated for this report. The figures quoted in the UI come from
`/model/metrics`, which reads the committed Phase 1/2 evidence files.

## Completed vs deferred

**Completed**

- Webhook ingestion with signature verification, dedupe, event filtering, private-repo and
  installation gating.
- Existing ML pipeline wired into the webhook path, unchanged; priority, urgency, completeness
  checks and clarification questions added.
- Proposal + nine-state approval machine, per-action approve/edit/remove, reject, revoke, expiry.
- Executor with full preflight, server-side allowlist, stale-issue detection, real-label validation,
  idempotency, per-action results, partial execution.
- Persistent schema with Alembic migration; SQLite default, PostgreSQL opt-in.
- GitHub App JWT → installation tokens; read client kept separate from the new write client.
- OAuth + allowlist sign-in, signed sessions (cookie and bearer), CSRF, origin check, rate limiting.
- Dashboard, queue, activity, deliveries, approvals read models.
- New and extended UI pages, 26 new frontend tests, 34 new backend tests beyond the Phase 4 commit.
- Documentation set and `.env.example`.

**Deferred (and why)**

| Deferred | Why |
| --- | --- |
| Live GitHub App installation and a real end-to-end write | Needs the owner's GitHub credentials; no credential was available in this environment, and a real write requires maintainer approval. Covered by mocked tests and the setup guide. |
| Push of the branch and opening the PR | No push credential in the sandbox; delivered as commits on the branch plus a bundle/patch and PR text for the owner to push. |
| PostgreSQL migration run against a real server | `psycopg` is not installed here; URL handling and schema creation are tested on SQLite, and the migration is dialect-neutral SQLAlchemy metadata. |
| Duplicate retrieval metrics (Precision@5 / Recall@5 / MRR) | Needs a human-verified duplicate set; the current curated set has 14 unverified pairs. Measuring it on unverified pairs would be fabricating evidence. The optional sentence-transformer comparison is specified but not shipped or claimed. |
| A trained priority model | No reliable priority labels exist in the audited data; the weighted heuristic is documented as a heuristic. |
| Server-side session revocation list | Sessions are stateless signed tokens; revocation is via allowlist removal or expiry. Documented as a limitation. |
| Distributed rate limiting | Single Render worker; the in-process limiter is abuse protection, not a boundary. Documented. |

## Known limitations

- **Question/Support is not labelled.** Test F1 is 0.0 (0/141 Frappe recall) for that class, so the
  proposal path deliberately never applies a Question/Support label from model output; a maintainer
  gets a comment proposal instead.
- **A priority label is only proposed for `critical` or `high`** and only when the repository really
  defines that label.
- **Duplicate candidates are a hint, not a decision.** Retrieval quality is unmeasured; the UI says
  so and the system never marks or closes an issue.
- **Stale approvals.** If an issue is edited between approval and execution the execution is refused
  (`409 stale_issue`) and the maintainer must review the new content. This is intended, and it means
  a busy thread may need re-approval.
- **Ephemeral storage on Render Free.** Without `DATABASE_URL` the audit trail and approvals do not
  survive a redeploy.
- **Cold starts.** The free API spins down after 15 minutes idle.
- **Transferred issues** are reported under their current repository; an issue transferred after a
  proposal is created will fail preflight as stale.
