# API contract

Everything the web app uses is listed here. The pre-existing Phase 3 routes are marked
**(unchanged)** — their paths, query parameters and response shapes are byte-for-byte what they
were before the approved-automation work, and the original tests still pin them.

Base URL: the deployed API origin (locally `http://localhost:8000`). All responses are JSON.
Dates are ISO-8601 UTC strings. IDs are database integers (proposals, actions, events) or GitHub
numbers (issues). **The browser never supplies a repository, issue, action or approval identity that
the server has not already stored** — mutation routes take only the identifier of a server-side row,
and the server re-derives everything else from that row.

## Conventions

### Errors

```json
{ "detail": "Proposal 7 is REJECTED and cannot be approved" }
```

Machine-readable codes are also sent in a response header `X-Error-Code` so the UI can branch
without parsing prose. Codes used: `invalid_transition`, `expired`, `revoked`, `rejected`,
`already_executed`, `not_approved`, `nothing_selected`, `action_not_allowed`, `invalid_label`,
`invalid_comment`, `installation_missing`, `github_app_not_configured`, `repository_not_allowlisted`,
`stale_issue`,
`csrf_failed`, `origin_not_allowed`, `not_a_maintainer`, `oauth_not_configured`, `rate_limited`, `duplicate_delivery`,
`unauthorised`, `forbidden`.

### Authentication and CSRF

| Mechanism | How |
| --- | --- |
| Session cookie | `hawkeye_session` — signed, server-issued, `HttpOnly`, `SameSite=Lax` (or `None` + `Secure` for cross-site), `Secure` when an HTTPS origin is configured. |
| Bearer fallback | `Authorization: Bearer <session_token>` using the token returned by `POST /auth/login` and `GET /auth/me`. For browsers/iframes that drop the cookie. |
| CSRF | Every mutating request (`POST`/`PATCH`/`DELETE`) **except** the GitHub webhook needs `X-CSRF-Token` equal to the token in `GET /auth/me`. Missing or mismatched token → `403 csrf_failed`. This applies to bearer sessions too. |
| Origin | A cross-origin `Origin` header (or the origin parsed from `Referer`) not listed in `CORS_ORIGINS`/`FRONTEND_ORIGIN` is rejected (`403 origin_not_allowed`). |
| Rate limits | Token buckets per client IP: login 10/min, approval/execute 30/min, webhook 600/min (configurable). Over the limit → `429 rate_limited`. |

Read routes on the analyzer (`/triage`, `/github/*`, `/demo/issues`, `/model*`, `/health`) need no
session. The maintainer routes below require a session whose login is in `ALLOWED_MAINTAINERS`, and
repository-scoped mutation routes additionally require that login to be allowed for the proposal's
repository.

### Maintainer routes

| Route | Session | Notes |
| --- | --- | --- |
| `GET /auth/me` | no (returns `authenticated: false`) | Capability probe + CSRF token. |
| `POST /auth/login` | yes | Allowlist or OAuth login. |
| `POST /auth/logout` | maintainer + CSRF | Clears the cookie and records `auth.logout`. |
| `POST /webhooks/github` | no (signature) | GitHub only. |
| `GET /dashboard/summary` | maintainer | |
| `GET /queue` | maintainer | |
| `GET /activity` | maintainer | |
| `GET /webhooks/deliveries` | maintainer | |
| `GET /repositories` | maintainer | |
| `GET /approvals`, `GET /approvals/{id}` | maintainer | |
| `POST /approvals/{id}/approve|reject|revoke|execute|feedback` | maintainer + repo scope | CSRF required. |
| `PATCH /approvals/{id}/actions/{action_id}` | maintainer + repo scope | CSRF required. |
| `DELETE /approvals/{id}/actions/{action_id}` | maintainer + repo scope | CSRF required. |
| `GET /automation/capabilities` | no | Booleans only; never a secret. |

---

## Existing routes (unchanged)

### `GET /health`

```json
{ "status": "ok", "service": "hawkeye-git-api", "version": "0.1.0" }
```

Unchanged. The automation code never touches it, so Render's health check cannot be affected by a
database or GitHub outage.

### `GET /model`

Model metadata: version ID, artifact SHA-256, class list, threshold, and the abstention policy. Read
from the committed artifact JSON, never from a database.

### `POST /triage`

Request:

```json
{ "title": "Sales Invoice submit fails", "body": "Traceback…", "repo": "frappe/erpnext" }
```

Response (existing keys unchanged). The approved-automation work **adds** an `priority`,
`clarification_questions` and `automation` block; nothing existing was removed or renamed:

```json
{
  "model_version": "triage-v1",
  "repo": "frappe/erpnext",
  "classification": { "…": "unchanged" },
  "urgency": { "…": "unchanged" },
  "missing_information": { "…": "unchanged" },
  "duplicates": { "…": "unchanged" },
  "priority": {
    "score": 61.0, "level": "high", "method": "weighted_rules_v1", "is_ml_model": false,
    "weights": { "severity": 0.35, "impact": 0.30, "urgency": 0.20, "blocker": 0.15 },
    "components": { "severity": 0.30, "impact": 0.0, "urgency": 0.25, "blocker": 0.0 },
    "explanation": "Priority score 61.0/100 -> recommended 'high'.",
    "evidence": [{ "component": "severity", "rule": "outage_or_crash", "match": "crash", "points": 0.3 }]
  },
  "clarification_questions": [
    { "field": "erpnext_version", "question": "Which ERPNext version…", "severity": "required" }
  ],
  "automation": { "proposed_actions": [ … ] }
}
```

`automation.proposed_actions` are **suggestions for the analyzer view only** — they are not
executed and are not persisted by `/triage`. Persistence and approval happen through the webhook
path. The route never calls GitHub.

### `GET /model/metrics`

Unchanged: metrics and provenance hashes built from committed files. `model_version` in the payload
remains `calibrated_linear_svc`.

### `GET /demo/issues`, `GET /github/issue`, `GET /github/repo-issues`

Unchanged. These use the read-only client (`GITHUB_TOKEN` or anonymous) and cannot mutate GitHub.

---

## Auth

### `GET /auth/me`

Always `200`, even anonymously — the web app uses it to decide what to render.

```json
{
  "authenticated": true,
  "login": "maintainer",
  "name": "Maintainer",
  "via": "dev",
  "csrf_token": "…",
  "session_token": "payload.signature",
  "allowed_repositories": "*",
  "capabilities": {
    "webhook_signature_verification": true, "github_app_authentication": true,
    "github_oauth_login": false, "allowlist_login": true, "llm_assistance": false,
    "session_secret_configured": true, "persistent_database": true,
    "read_only_pat": false, "dry_run_executor": false
  }
}
```

Anonymous:

```json
{ "authenticated": false, "reason": "no_session", "oauth_configured": false,
  "dev_login_enabled": true, "capabilities": { "…": "same booleans" } }
```

`capabilities` reports only whether something is usable. No value, prefix or length of a secret is
ever returned. `persistent_database` is `true` when an explicit `DATABASE_URL` is set **or** the
default local SQLite file is reachable — it is not a test of `DATABASE_URL` alone.
`github_app_authentication` is `true` only when both the App id and a private key (path or inline) are
configured; while it is `false`, `POST /approvals/{id}/execute` refuses with
`409 github_app_not_configured` and nothing is written.

### `POST /auth/login`

```json
{ "login": "maintainer", "next": "/approvals" }
```

- Available when `AUTH_DEV_LOGIN=1`. The login must be in `ALLOWED_MAINTAINERS`; otherwise `403`.
- Refused when `SESSION_SECRET` is unset (fail closed, `503`).
- Sets the session cookie and returns the same shape as `GET /auth/me` (with a CSRF token).

Production sign-in is `GET /auth/github/authorize` → GitHub OAuth → `GET /auth/github/callback`,
which exchanges the code, checks the login against `ALLOWED_MAINTAINERS`, and issues the same
session. Both routes return `503` when `GITHUB_CLIENT_ID`/`GITHUB_CLIENT_SECRET` are unset.

### `POST /auth/logout`

Requires a maintainer session with a valid CSRF token. Clears the session cookie and records `auth.logout`. Sessions are stateless signed tokens, so this cannot invalidate a copy of the token held elsewhere — remove the login from `ALLOWED_MAINTAINERS` for that.

---

## Webhook

### `POST /webhooks/github`

Headers GitHub sends: `X-GitHub-Event`, `X-GitHub-Delivery`, `X-Hub-Signature-256`,
`X-GitHub-Hook-Installation-Target-ID`.

Processing order (each step is a test):

1. Body size cap (1 MB). Larger payloads are rejected `413 payload_too_large`.
2. `X-Hub-Signature-256` verified over the **raw body bytes** with HMAC-SHA256 and
   `GITHUB_WEBHOOK_SECRET` (constant-time comparison). Missing header, wrong scheme or wrong digest
   → `401`, delivery recorded `rejected`, `webhook.signature_rejected` audited. With no secret
   configured verification cannot succeed (`webhook_secret_not_configured`), so the endpoint **fails
   closed** and no payload is ever processed unverified.
3. A missing `X-GitHub-Delivery` → `400 missing_delivery_id`.
4. Dedupe on `X-GitHub-Delivery`. A repeat is acknowledged `200 {status: "duplicate"}` with
   `webhook.duplicate_ignored`; no triage, no proposal, no extra write.
5. Event filter: only `issues` with action `opened`, `edited` or `reopened` is processed. `pull_request`
   events are always ignored (`pull_request_ignored`), as are other events and other actions.
6. Private repositories and installations not in `ALLOWED_INSTALLATIONS` are ignored and audited.
7. The issue is upserted, the content fingerprint recomputed, the existing ML pipeline run
   (`triage.completed`), and a PENDING proposal created with the eligible actions.

Response body is a small JSON object: `{ "status": …, "detail": …, "delivery_id": … }` where
`status` is one of `rejected` (401/400/413), `duplicate` (200), `ignored` (202 — `event_ignored`,
`pull_request_ignored`, `action_ignored`), `accepted` (200, the delivery passed every gate and is
handed to the processor) or `processed` (200, triage + proposal recorded). If the processor itself
fails the endpoint answers `503 failed` or `500 failed` with the reason, and the issue row is still
stored: GitHub gets an honest error and the audit trail keeps the failure.

---

## Read models

### `GET /dashboard/summary`

```json
{
  "totals": { "repositories": 1, "issues": 3, "issues_analysed": 3, "triage_runs": 4,
              "proposals": 3, "pending_approvals": 2, "awaiting_execution": 1,
              "successful_actions": 5, "failed_actions": 1, "skipped_actions": 0,
              "needs_human_review": 1, "critical_or_high_priority": 2,
              "incomplete_issues": 1, "issues_with_duplicate_hint": 2 },
  "proposal_states": { "PENDING": 2, "EXECUTED": 1 },
  "category_distribution": { "Bug": 2, "Feature Request": 0, "Documentation": 0,
                             "Question/Support": 0, "withheld": 1 },
  "priority_distribution": { "critical": 1, "high": 1, "medium": 1, "low": 0, "unknown": 0 },
  "model_versions": { "triage-v1": 4 },
  "recent_activity": [ { "id": 9, "at": "…", "event_type": "github.executed", "actor": "maintainer",
                         "actor_type": "maintainer", "repository": "frappe/erpnext",
                         "issue_number": 42, "proposal_id": 7, "delivery_id": null,
                         "summary": "…", "detail": {} } ],
  "viewer": "maintainer"
}
```

Every value is a `COUNT`/`GROUP BY` over the database at request time. Nothing is cached and
nothing is hard-coded. Category distribution uses the latest triage run per issue.

### `GET /queue`

Query parameters (all optional): `search` (title, `repo#number` or author), `category`
(`Bug` | `Feature Request` | `Documentation` | `Question/Support` | `withheld`), `priority`
(`critical` | `high` | `medium` | `low` | `unknown`), `review` (`true` = withheld classification),
`duplicates` (`true` = has at least one candidate), `approval` (`PENDING` | `APPROVED` | `EXECUTING`
| `EXECUTED` | `FAILED` | `PARTIALLY_EXECUTED` | `EXPIRED` | `REJECTED` | `REVOKED` | `none`),
`limit` (≤ 200, default 50), `offset`. Unknown values → `422`.

```json
{ "total": 1, "limit": 50, "offset": 0,
  "items": [ {
    "issue": { "id": 1, "repository": "frappe/erpnext", "number": 101, "title": "…",
               "html_url": "…", "state": "open", "labels": [], "author_login": "reporter",
               "github_updated_at": null, "content_fingerprint": "…" },
    "triage": { "run_id": 1, "created_at": "…", "model_version": "triage-v1",
                "category": "Bug", "candidate_category": "Bug", "confidence": 0.9,
                "threshold": 0.6, "review_status": "auto_triaged", "review_reasons": [],
                "warnings": [], "priority_score": 61, "priority_level": "high",
                "priority_explanation": "…", "urgency_score": 25, "complete": true,
                "missing_required": [], "clarification_questions": [],
                "duplicate_count": 1, "top_duplicate": { "…": "…" },
                "duplicate_threshold_hint": 0.5,
                "analysis": { "…": "the full stored triage payload" },
                "explanation_summary": "…" },
    "approval": { "proposal_id": 7, "state": "PENDING", "action_count": 2,
                  "approved_count": 0, "expires_at": "…" } } ] }
```

`category` is `null` when the model abstained; `review_status` says why. `approval` is `null` for
an issue that has no proposal.

### `GET /activity`

Query: `limit` (≤ 500, default 100), `offset`, `event_type`, `repository`, `proposal_id`.
Newest first (descending `id`).

```json
{ "total": 2, "limit": 100, "offset": 0,
  "event_types": { "github.executed": 1, "proposal.created": 1 },
  "items": [ { "id": 9, "at": "…", "event_type": "github.executed", "actor": "maintainer",
               "actor_type": "maintainer", "repository": "frappe/erpnext", "issue_number": 42,
               "proposal_id": 7, "delivery_id": null, "summary": "…", "detail": {} } ] }
```

`detail` is redacted on write: any key matching `secret|token|password|authorization|cookie|api_key|private_key|signature` is replaced with `"[redacted]"`, and values are truncated. Event types currently
emitted: `webhook.signature_rejected`, `webhook.invalid_payload`, `webhook.duplicate_ignored`,
`webhook.ignored`, `webhook.installation_rejected`, `webhook.private_repository_ignored`,
`issue.received`, `triage.completed`, `triage.failed`, `proposal.created`,
`proposal.action_edited`, `proposal.action_removed`, `approval.request_received`,
`approval.expired`, `approval.revoke`, `approval.executing`, `approval.execute_requested`,
`approval.executed`, `approval.failed`, `approval.partially_executed`, `approval.execute_refused`,
`execution.preflight_failed`,
`github.executed`, `github.execution_failed`, `github.execution_skipped`, `maintainer.feedback`,
`auth.logout`.

### `GET /webhooks/deliveries`

Query: `limit` (≤ 200, default 50), `offset`, `status`. Newest first.

```json
{ "total": 2, "limit": 50, "offset": 0,
  "items": [ { "id": 1, "delivery_id": "d-1", "event": "issues", "action": "opened",
               "repository": "frappe/erpnext", "issue_number": 42, "signature_verified": true,
               "status": "processed", "received_at": "…", "processed_at": "…", "error": null } ] }
```

`signature_verified: false` rows are stored only for rejected deliveries — no payload from them is
triage-processed.

### `GET /repositories`

```json
{ "items": [ { "id": 1, "full_name": "frappe/erpnext", "installation_id": 12345,
               "is_active": true, "last_synced_at": "2026-12-18T10:00:00Z" } ] }
```

Every repository HawkEye has seen from a signed webhook, with the installation that will be used for
writes (`installation_id` is `null` when the event carried none — in that case execution is refused
with `409 installation_missing`).

---

## Approvals

### `GET /approvals`

Query: `state` (one of the nine states, or omit for all), `repository`, `limit` (≤ 200, default 50),
`offset`. Unapproved proposals past their TTL are flipped to `EXPIRED` before the query runs.

```json
{ "total": 1, "limit": 50, "offset": 0, "counts": { "PENDING": 1 }, "viewer": "maintainer",
  "items": [ { "id": 7, "state": "PENDING", "issue": { "…": "…" }, "prediction": { "…": "…" },
               "reviewed_snapshot": { "content_fingerprint": "…" },
               "actions": [ { "id": 11, "kind": "add_label",
                              "payload": { "label": "bug", "purpose": "category" },
                              "rationale": "…", "approved": false, "status": "proposed",
                              "execution": null } ],
               "expires_at": "…", "decided_by": null, "decided_at": null, "decision_note": null,
               "created_at": "…", "updated_at": "…", "execution_started_at": null,
               "execution_finished_at": null, "history": [ { "…": "audit events for this proposal" } ] } ] }
```

`prediction` carries the separately-labelled facts the approver needs: `model_version`, `category`
(assigned, may be `null`), `candidate_category`, `confidence`, `threshold`, `review_status`,
`review_reasons`, `priority_score`, `priority_level`, `urgency_score`, `duplicate_candidates`,
`completeness_complete`. The UI renders them as separate blocks — never merged into one score.

### `GET /approvals/{proposal_id}`

Same object as one item above, plus `execution` when the proposal has been executed at least once:

```json
"execution": { "proposal_state": "EXECUTED",
               "executed": [ { "action_id": 11, "kind": "add_label", "payload": { "label": "bug" },
                               "object_url": "https://github.com/…" } ],
               "failed": [], "skipped": [], "error": null }
```

`404` if the proposal does not exist. `403` if the viewer is not a maintainer for its repository.

### `POST /approvals/{proposal_id}/approve`

```json
{ "action_ids": [11], "note": "category label is correct" }
```

- `action_ids` must be a non-empty subset of the proposal's own actions. IDs from another proposal,
  or unknown IDs, are rejected `422` — the server never trusts a client-supplied action set.
- Marks exactly those actions approved, leaves the rest unapproved, moves the proposal
  `PENDING → APPROVED`, records the approver and note, sets the expiry, audits `approval.approved`.
- Only a `PENDING` proposal can be approved; already-expired ones are flipped to `EXPIRED` first and
  rejected `409 expired`.

### `POST /approvals/{proposal_id}/reject`

`{ "note": "…" }`. `PENDING → REJECTED`. **A rejected proposal can never be approved or executed** —
the executor refuses it before any GitHub call (`409 rejected`), and the UI offers no execute button.

### `POST /approvals/{proposal_id}/revoke`

`{ "note": "…" }`. Revokes an approval before execution (`APPROVED → REVOKED`). Refused while
`EXECUTING` or after `EXECUTED`.

### `PATCH /approvals/{proposal_id}/actions/{action_id}`

`{ "payload": { "body": "corrected comment" }, "rationale": "…" }`. Only while the proposal is
`PENDING`. The payload is re-validated against the action allowlist and label rules; a `kind` change
is not allowed. Audits `proposal.action_edited`.

### `DELETE /approvals/{proposal_id}/actions/{action_id}`

Removes an action from a `PENDING` proposal (`proposal.action_removed`). The last remaining action
cannot be removed (`422`) — reject the proposal instead.

### `POST /approvals/{proposal_id}/execute`

No body. Runs the pre-execution checks in this order, refusing at the first failure:

1. Caller is a maintainer for the repository (`403 repository_not_allowlisted`).
2. Proposal belongs to that repository and issue.
3. State is one of `APPROVED`, `FAILED`, `PARTIALLY_EXECUTED`. `REJECTED`, `REVOKED`, `EXPIRED`,
   `PENDING`, `EXECUTED`, `EXECUTING` are refused with their own code.
4. Approval has not expired.
5. There is at least one approved action, and **only approved actions are executed**.
6. Each approved action passes the server-side allowlist: only `add_label` and `post_comment`; label
   length/format; comment non-empty and bounded.
7. An installation id is recorded for the repository, and the GitHub App is configured
   (`409 github_app_not_configured` otherwise). Both checks are skipped in `EXECUTOR_DRY_RUN` mode,
   which never contacts GitHub and needs no credentials.
8. The issue is re-fetched from GitHub through the App write client, and the live `updated_at` **and**
   content fingerprint are compared with the values captured at review time. A mismatch invalidates
   the approval (`409 stale_issue`) and nothing is written.
9. Labels are validated against the repository's real labels; a label the repository does not define
   is skipped (`github.execution_skipped`), never created.
10. Already-executed actions are skipped using a per-proposal/action/snapshot idempotency key, so a
    double submit cannot add the same label or comment twice.

A refusal at step 1–9 returns the error above and records `approval.execute_refused` with the code
and the proposal's unchanged state, so the audit trail shows the attempt. The proposal keeps its
state and can be retried once the cause is fixed.

The response is `GET /approvals/{id}` plus the `execution` block shown above. Possible terminal states
after an execute call: `EXECUTED` (all approved actions succeeded or were skipped as
already-applied), `PARTIALLY_EXECUTED` (some succeeded, some failed),
`FAILED` (none succeeded). Preflight refusals leave the proposal in its previous state and write
nothing.

Possible writes, and only these: `POST /repos/{o}/{r}/issues/{n}/labels` (category label,
approved priority label) and `POST /repos/{o}/{r}/issues/{n}/comments` (triage summary,
missing-information request). No close, no assignment, no duplicate marking, no label creation.
Question/Support is never labelled from model output alone.

### `POST /approvals/{proposal_id}/feedback`

```json
{ "field": "category", "predicted": "Bug", "corrected": "Feature Request", "note": "…" }
```

Records a maintainer correction (`maintainer_feedback`, `maintainer.feedback` audit event) for later
analysis. It does not modify the model, the artifacts, or any label.

---

## Data model

| Table | Purpose | Key constraints |
| --- | --- | --- |
| `repositories` | Installed repositories | unique `full_name`; `installation_id`, label cache |
| `webhook_deliveries` | Every webhook attempt | unique `delivery_id`; `signature_verified`, `status`, `error` |
| `issues` | Issue snapshot at last triage | unique (`repository_id`, `number`); `content_fingerprint`, `github_updated_at` |
| `triage_runs` | One row per triage execution | `model_version`, category/confidence/threshold, priority fields, full `analysis` JSON |
| `action_proposals` | Approval unit | `state`, `expires_at`, `decided_by`, `reviewed_snapshot`, `payload_hash` |
| `proposed_actions` | One row per proposed write | unique (`proposal_id`, `dedupe_key`); `kind`, `payload`, `approved`, `status` |
| `action_executions` | One row per GitHub write attempt | unique `idempotency_key`; status, HTTP status, response body, error, actor |
| `maintainer_feedback` | Corrections | `field`, `predicted`, `corrected`, `maintainer` |
| `audit_events` | Append-only trail | `event_type`, `actor`, `actor_type`, `repository`, `issue_number`, `proposal_id`, `delivery_id`, redacted `detail` |

Migrations live in `services/api/migrations/versions/` (`0001_initial.py`) and are applied with
`alembic upgrade head` from `services/api` (`alembic.ini`). SQLite is the default
(`services/api/.data/hawkeye.db`); set `DATABASE_URL=postgresql+psycopg://…` for PostgreSQL.

## Guarantees

- **No GitHub mutation without an approved action.** Every write goes through
  `executor.execute_proposal`, which refuses anything not explicitly approved and unexpired.
- **The classifier is the only classifier.** `priority.method` is `weighted_rules_v1` with
  `is_ml_model: false`, and the UI labels it as a heuristic.
- **Abstention is visible.** A withheld category is `null`, with `review_reasons`, in the API and in
  the UI. The system never invents a category to fill the field.
- **The audit trail is complete.** Every webhook outcome, triage run, decision, edit, execute
  attempt and GitHub response is a row. Rejected and ignored deliveries are recorded too.
- **Nothing is claimed that was not measured.** Duplicate candidate quality is `metrics: null`
  (14 unverified pairs); the UI says so.
