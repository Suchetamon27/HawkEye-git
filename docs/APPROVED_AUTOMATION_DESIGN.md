# Approved automation design

How a GitHub issue travels from a webhook to an approved, audited GitHub write — and where the
system is deliberately allowed to refuse to act.

## The invariant

> **No GitHub mutation ever happens without an explicit, unexpired maintainer approval of the
> specific action, checked again on the server at execution time.**

Everything below exists to make that sentence true even when the browser, the network, the model or
the maintainer's intent is wrong. A recommendation is never presented as executed: the UI shows
proposed actions as proposals, and only an execution result (from `action_executions`) as done.

## Flow

```text
GitHub issue event
       │  POST /webhooks/github  (HMAC-SHA256 over raw body, X-GitHub-Delivery dedupe)
       ▼
 webhook.py ── signature? no ──▶ 401 rejected, audit webhook.signature_rejected
       │ yes
       ├── delivery seen? ──▶ 200 duplicate, audit webhook.duplicate_ignored
       ├── pr event / wrong action / private repo / installation not allowed ──▶ 202 ignored, audited
       ▼
 processor.py: upsert issue (fingerprint + updated_at), run the EXISTING ML pipeline
       │  triage.completed  (calibrated LinearSVC, threshold 0.60, abstention preserved)
       ▼
 intelligence layer (src/triage/priority.py, clarification.py)
       │  priority = 0.35·S + 0.30·I + 0.20·U + 0.15·B   (weighted rules, NOT a trained model)
       │  urgency is computed separately, never merged into the classifier score
       │  category-specific completeness checks + clarification questions
       ▼
 proposals.py: build the eligible actions, write action_proposals(PENDING) + proposed_actions
       │  actions are only: add_label (category, or an approved priority label) and post_comment
       │  (triage summary, missing-information request). Nothing else can be constructed.
       │  Question/Support is never labelled from model output alone. Category labels are only
       │  proposed when the model did not abstain (review_status == auto_triaged).
       ▼
  ┌────────────────  maintainer workspace (React)  ─────────────────┐
  │  Approvals page: prediction, priority with component evidence,  │
  │  duplicates (unverified), missing info, each proposed action,   │
  │  per-action checkbox / edit / remove, approve / reject / revoke │
  └───────────────────────────────┬─────────────────────────────────┘
                                  │ POST /approvals/{id}/approve  {action_ids, note} + CSRF
                                  ▼
 approvals.py: PENDING → APPROVED, only the listed action_ids get approved, expiry set, audited
                                  │
                                  │ POST /approvals/{id}/execute + CSRF
                                  ▼
 executor.py: preflight (see below) → GitHub App write client → action_executions rows
                                  │
                                  ▼
 audit_events: approval.executing, github.executed / github.execution_failed,
               approval.executed | approval.partially_executed | approval.failed
```

## State machine

Enforced in `src/automation/approvals.py`. Every transition is a server-side function; no route
writes `proposal.state` directly.

```text
                ┌───────────── reject ─────────────▶ REJECTED  (terminal, never executable)
                │
   PENDING ─────┼───────────── revoke ─────────────▶ REVOKED   (terminal)
                │
                ├───────────── expiry (TTL) ───────▶ EXPIRED   (terminal)
                │
                └───────────── approve ────────────▶ APPROVED ──┐
                                                                 │ expiry ─▶ EXPIRED
                                                                 │ revoke ─▶ REVOKED
                                                                 ▼
                                                             EXECUTING
                                                       ┌─────────┼────────────┐
                                                       ▼         ▼            ▼
                                                   EXECUTED   PARTIALLY_    FAILED ──retry──▶ EXECUTING
                                                 (terminal)   EXECUTED
```

| State | Meaning | Who sets it |
| --- | --- | --- |
| `PENDING` | Proposal created, no decision yet | processor |
| `APPROVED` | At least one action explicitly approved, not expired | maintainer |
| `REJECTED` | Maintainer rejected the proposal. **Terminal — never executable.** | maintainer |
| `EXECUTING` | Executor holds the proposal and is mid-write | executor |
| `EXECUTED` | Every approved action either succeeded or was skipped as already applied | executor |
| `FAILED` | No approved action succeeded; retryable | executor |
| `PARTIALLY_EXECUTED` | Some succeeded, some failed; retryable for the rest | executor |
| `EXPIRED` | TTL passed before execution | any read path |
| `REVOKED` | Approval withdrawn before execution | maintainer |

Allowed transitions are a literal table (`ALLOWED`); anything else raises a `TransitionError` that
the API turns into `409` with an `X-Error-Code`. The rejection path is tested explicitly: a
`REJECTED` proposal cannot be approved, edited, or executed, and the executor refuses before it
constructs a GitHub client.

## Pre-execution checks, in order

`executor.execute_proposal` re-validates everything the browser could have lied about. Each check
has a code and a test.

| # | Check | Failure |
| --- | --- | --- |
| 1 | Caller is a maintainer for the proposal's repository (`ALLOWED_MAINTAINERS`, repo-scoped) | `403 repository_not_allowlisted` |
| 2 | Proposal's issue belongs to that repository | (same as 1) |
| 3 | State is `APPROVED`, `FAILED` or `PARTIALLY_EXECUTED` | `409 rejected` / `revoked` / `expired` / `already_executed` / `not_approved` |
| 4 | `expires_at` is in the future | `409 expired` |
| 5 | At least one action is marked approved | `422 nothing_selected` |
| 6 | Each approved action passes the allowlist and payload rules | `422 action_not_allowed` / `invalid_label` / `invalid_comment` |
| 7 | The repository has a recorded installation id, and the GitHub App is configured | `409 installation_missing` / `409 github_app_not_configured` |
| 8 | Re-fetch the live issue; compare `updated_at` and the content fingerprint with the reviewed snapshot | `409 stale_issue` (approval invalidated, nothing written) |
| 9 | Labels exist in the repository | skipped, `github.execution_skipped` |
| 10 | Action not already executed (idempotency key) | skipped, no second write |

`EXECUTOR_DRY_RUN=1` skips the client construction (step 7's credential requirement) and the live
re-read (step 8) entirely: nothing is sent to GitHub, so no App, JWT or network is needed. The run
records each approved action as `skipped_already_applied` with `note: dry_run_executor_enabled` and
ends `EXECUTED`. It is a demo/load-test switch and must be off in production.

A refusal at any of these steps writes an `approval.execute_refused` audit event carrying the
machine code, the HTTP status and the proposal's (unchanged) state.

Check 8 is the reason a stale approval cannot write: if the reporter edited the issue after the
maintainer reviewed it, the execution is refused and the maintainer sees the new issue and can
approve again. Check 10 is the answer to a double-click or a resubmitted request: the
`action_executions` table has a unique `idempotency_key` derived from
`(proposal_id, action_id, reviewed_snapshot_fingerprint)`, and the executor checks the existing rows
before calling GitHub.

## Permitted writes (allowlist)

Defined in `src/automation/config.py` as `ALLOWED_ACTION_KINDS = {"add_label", "post_comment"}` with
`PROHIBITED_ACTION_KINDS = {close_issue, assign, set_milestone, lock, merge, delete_comment,
reopen_issue, transfer_issue}`. The allowlist is checked in three places: when actions are proposed,
when a maintainer edits an action payload, and again inside the executor before any HTTP call. A
`kind` cannot be changed by editing a payload.

| Permitted | Condition |
| --- | --- |
| Category label | Only when `review_status == auto_triaged`. `Question/Support` is never labelled from model output alone — the proposal carries a comment asking the reporter instead. Mapped through `HAWKEYE_CATEGORY_LABELS` or the built-in defaults, and validated against the repository's real labels. |
| Priority label | Only `critical` or `high`, and only when the repository really defines that label. `method: weighted_rules_v1`, `is_ml_model: false` — the proposal says so in its rationale. |
| Triage summary comment | Deterministic template (or schema-validated LLM prose when configured). States that it is an automated summary and that a maintainer approved it. |
| Missing-information request | Built from the clarification questions for the issue's category. |

Prohibited, in the allowlist *and* by the GitHub App's own permissions (see
[GITHUB_APP_SETUP.md](GITHUB_APP_SETUP.md)): closing, reopening, assigning, marking duplicate,
locking, milestones, merging, deleting comments. There is no code path that can construct those calls
and no "generic GitHub request" helper exposed to the LLM or the browser.

## Where the ML stops and the rules start

| Output | Source | How it is labelled |
| --- | --- | --- |
| Category, confidence, probabilities, abstention | Calibrated LinearSVC (frozen artifact v1, threshold 0.60) | "Calibrated model", with the artifact hash from `/model` |
| Priority score and level | Weighted rules: 0.35 severity + 0.30 impact + 0.20 urgency + 0.15 blocker | "Weighted heuristic: not a trained model and not validated against priority labels" |
| Urgency | Existing rules engine, reported separately as 0–100 | Its own card; feeds only the 0.20 weight |
| Duplicate candidates | TF-IDF cosine baseline, top-3 per repository | "Experimental · unverified", with the cosine value and `metrics: null` |
| Missing information | Existing detector + category-specific checks | "Completeness checks", with clarification questions |
| Recommended actions | Deterministic builder over the above | "Proposal — nothing is written until you approve" |

An LLM, when enabled (`LLM_API_KEY`), may only rewrite summary prose. It cannot classify, cannot
score priority, cannot create or approve actions, and its output is validated against a schema
before it is stored. When the key is unset the deterministic templates are used and `/auth/me`
reports `llm_assistance: false`.

## Idempotency and replay

- **Webhook**: unique `webhook_deliveries.delivery_id`. A replay returns `duplicate` and does nothing.
- **Proposal**: unique (`issue_id`, `payload_hash`) so a re-delivered or edited event for the same
  content does not create a second proposal; an `edited` event with different content supersedes the
  old snapshot.
- **Execution**: unique `action_executions.idempotency_key`; a check happens before the HTTP call and
  the unique constraint catches the race.

## Data model summary

`repositories`, `webhook_deliveries`, `issues`, `triage_runs`, `action_proposals`,
`proposed_actions`, `action_executions`, `audit_events` (+ `maintainer_feedback` for recorded
corrections). Created by `alembic upgrade head` from `services/api`. SQLAlchemy models live in
`src/persistence/models.py`; the engine is created lazily per settings so tests can point
`DATABASE_URL` at a temporary SQLite file.

## Failure behaviour

| Failure | What happens |
| --- | --- |
| Bad/absent signature | `401`, nothing processed, delivery stored as `rejected` |
| No webhook secret configured | Verification cannot pass, so every delivery is rejected — fail closed |
| GitHub App not configured | Proposals are still created; execution is refused with `409 installation_missing`/`422`, and `/auth/me` reports `github_app_authentication: false` |
| GitHub returns 5xx/429 | Execution records the failure (`action_executions.status = failed`, HTTP status, error text), the proposal becomes `FAILED`/`PARTIALLY_EXECUTED`, and the maintainer can retry. Each action is its own commit, so actions that already succeeded are never rolled back or repeated |
| Label already present on the issue | Skipped as `skipped_already_applied` (`label_already_present`), audited as `github.execution_skipped`; not an error |
| Label not defined by the repo | Never proposed: `labels.validate_against_repository` reads the repository's real labels while building the proposal and an unknown label is recorded in the proposal trace as `label_not_in_repository`. If the label list cannot be fetched at all (`labels_checked: false`, e.g. no App client), **no label is proposed** — a guessed name is never sent. If a label disappears between proposal and execution, the GitHub call fails and is recorded as a failed action |
| Issue edited after review | `409 stale_issue`, approval invalidated, nothing written |
| Duplicate execute call | Second call is a no-op (skipped as already executed) |
| Triage raises | `triage.failed` audited, issue stored, `503`/`500` returned so GitHub knows the delivery failed |

## What this design deliberately does not do

- It does not close, assign or mark anything as duplicate — that stays a human decision.
- It does not train or invent a priority model; the priority score is deterministic arithmetic on
  documented rules, and it says so.
- It does not measure duplicate retrieval quality; the curated set has 14 unverified pairs, so no
  Precision@5 / Recall@5 / MRR is reported anywhere. An optional sentence-transformer comparison is
  documented as a future evaluation, not shipped as a claim.
- It does not let an LLM author a GitHub call.
