# Security model

What HawkEye protects, how, and what it deliberately does not claim. Every control named here has a
test in `services/api/tests/`.

## Assets

| Asset | Why it matters |
| --- | --- |
| The maintainers' GitHub repositories | HawkEye holds an App installation that can write labels and comments. A bug here means unwanted writes on a real project. |
| GitHub App private key, webhook secret, OAuth client secret, session secret, LLM key | Long-lived credentials. Read only in `src/automation/config.py`; never logged, never returned by any endpoint. |
| Maintainer session cookie / bearer token | Impersonation would let an attacker approve actions. |
| The approval audit trail | The evidence that every write was human-approved. Must be append-only and complete. |
| The frozen ML artifacts | Reproducibility. Hash-checked on load; no endpoint can rewrite them. |

## Principal controls

### 1. No write without an explicit per-action approval

The executor refuses unless the proposal is `APPROVED` (or retryable `FAILED` /
`PARTIALLY_EXECUTED`), unexpired, and the specific action rows are marked `approved = true`. The
approval route only accepts `action_ids` that already belong to that proposal. There is no endpoint
that takes a repository, issue, label or comment from the browser and forwards it to GitHub.

### 2. Server-side action allowlist

`ALLOWED_ACTION_KINDS = {"add_label", "post_comment"}`. `PROHIBITED_ACTION_KINDS` names the things
that are explicitly rejected (close, assign, milestone, lock, merge, delete comment, reopen,
transfer). The allowlist is enforced at proposal time, at edit time, and again in the executor before
the HTTP call. A payload edit cannot change an action's `kind`.

### 3. Webhook authenticity

- `X-Hub-Signature-256` is verified with HMAC-SHA256 over the raw body using
  `hmac.compare_digest`. Missing header, wrong scheme or wrong digest → `401`, delivery stored as
  `rejected`, `webhook.signature_rejected` audited.
- No webhook secret configured → verification can never succeed, so the route fails closed.
- Bodies over 1 MB are refused (`413`).
- `X-GitHub-Delivery` is unique in the database; replays are `duplicate`, not re-processed.
- Only `issues.opened|edited|reopened` are processed. Pull request events are rejected even if they
  arrive on the `issues` event with an `issue.pull_request` field.
- Private repositories are ignored unless explicitly in scope, and installations outside
  `ALLOWED_INSTALLATIONS` (when set) are ignored and audited.

### 4. Maintainer identity

- GitHub OAuth (preferred): `GET /auth/github/authorize` → GitHub → `GET /auth/github/callback`. The
  OAuth access token is exchanged for the login and then dropped — it is never stored or sent to the
  browser.
- The login is checked against `ALLOWED_MAINTAINERS` at callback time **and on every request**, so
  removing someone takes effect immediately. A login may be scoped: `alice:frappe/erpnext` can only
  act on that repository; a bare login can act on any repository HawkEye has seen.
- `AUTH_DEV_LOGIN=1` enables `POST /auth/login` for local development only. It is off by default, it
  still requires an allowlisted login, and the README says not to set it in production.

### 5. Session transport

- The session is a signed blob (`base64url(payload).base64url(HMAC-SHA256)`) containing login,
  timestamps and a random CSRF token. It is **stateless and signed**, not a server-side session
  store; revocation therefore relies on expiry (default 8 h), on removing the login from the
  allowlist, and on the client discarding the cookie/token. There is no server-side session table.
- Delivered as an `HttpOnly` cookie `hawkeye_session`, `SameSite=Lax` by default (or `None` +
  `Secure` when the web app is on another site over HTTPS), `Secure` whenever a configured origin is
  HTTPS. `COOKIE_SECURE` / `COOKIE_SAMESITE` override this.
- Browsers that drop the cookie (some embedded iframes) can send `Authorization: Bearer <token>`
  using the same signed value. **This carries the same CSRF requirement** — the token is not a
  substitute for CSRF protection because it is also stored in JS-readable memory.
- A missing `SESSION_SECRET` disables login (`500 not_configured`) rather than falling back to a
  default secret.

### 6. CSRF and origin

- Every mutating route except the webhook requires `X-CSRF-Token` equal to the session's CSRF token
  (`hmac.compare_digest`). Missing or wrong → `403 csrf_failed`. This includes the bearer path.
- The `Origin` header (or the origin parsed from `Referer`) is checked against `CORS_ORIGINS` /
  `FRONTEND_ORIGIN`; an unlisted origin is refused with `403 origin_not_allowed`. Requests with no
  `Origin` (server-to-server, same-origin navigations) are allowed, as the CSRF token is still
  required.
- CORS credentials are enabled only for the configured origins.

### 7. Rate limiting

In-process sliding window per client IP (`src/automation/ratelimit.py`): login 10/min, approval and
execution 30/min, webhook 600/min, all configurable. This is abuse protection and is explicitly not
a security boundary — the allowlist, CSRF and signature checks are. A single Render worker means one
limiter process; a multi-worker deployment would need a shared store.

### 8. Input validation and trust boundaries

- Every request body is a Pydantic model: length caps on notes, labels, comments and search terms;
  enum checks on filters and states; `action_ids` typed as a list of ints.
- **The browser never supplies identity.** It sends a proposal id, action ids, a note, or filter
  values. The repository, issue number, payload and approver are all derived server-side from the
  row that the id points at.
- `current_session` re-reads the HTTP request on every call; nothing is trusted from the client
  except the signed session.
- Unknown path parameters that do not resolve to a stored row → `404`, never a fallback.

### 9. Secret handling

- All secrets live in server-side environment variables (`.env.example` documents them). None has a
  `VITE_` prefix; only `VITE_API_BASE_URL` reaches the browser bundle and it is not a secret.
- `GET /auth/me` and `GET /automation/capabilities` return booleans only; no secret value, length or
  prefix is exposed. `persistent_database` reports whether storage is usable (set `DATABASE_URL` or a
  writable default SQLite file), not whether a particular environment variable is present.
- The audit trail has a redaction filter: any detail key matching
  `secret|token|password|passwd|authorization|cookie|api[_-]?key|private[_-]?key|signature` is
  stored as `"[redacted]"`; values are length-capped; nested dicts/lists are walked to a depth cap.
- Webhook bodies are stored for debugging; the signature header is stored, but it is a digest of the
  body with the secret and is not reversible. Delivery rows never store the secret.

### 10. GitHub App permissions

The App should be created with the minimum it needs: **Issues: read & write** (labels and comments
both live on the Issues permission), **Metadata: read**. No `contents`, `pull_requests`,
`administration`, `members`. The setup guide states that anything more is unnecessary for the
shipped feature set. Even if the App were granted more, the code cannot call those endpoints.

### 11. LLM guardrails

Off by default (`LLM_API_KEY` unset → deterministic prose and an explicit "no LLM configured"). When
on: the model is asked only for summary text; the reply is parsed and validated against a schema and
rejected on any mismatch; the LLM never sees a GitHub credential and holds no ability to create,
approve or execute an action; prompt-injected instructions inside an issue body cannot cause a write
because no code path connects LLM output to the executor.

### 12. Persistence and database credentials

`DATABASE_URL` is server-side only. SQLAlchemy Core/ORM with bound parameters throughout (no string
interpolation into SQL). SQLite is the default for local/test; PostgreSQL in production via
`postgresql+psycopg://`. Migrations are explicit (`alembic upgrade head`), not `create_all` on boot,
so a production schema change is a reviewed file.

## Threats and mitigations

| Threat | Mitigation |
| --- | --- |
| Forged webhook triggers triage/proposals | HMAC signature over raw body; fail closed without a secret |
| Replayed webhook double-creates proposals | Unique `delivery_id`, unique (`issue_id`, `payload_hash`) |
| Attacker with the session cookie but not the CSRF token | CSRF header on every mutation; `SameSite` cookie |
| CSRF via a malicious page posting to the API | CSRF token + Origin check + SameSite |
| XSS-steals-token scenario | Cookie is `HttpOnly`; the bearer token lives only in memory, never in storage |
| Approver tampers with a label/comment payload in devtools | Payload validated against action rules at edit and at execution |
| Approver tries to act on a repository they are not scoped for | `allows_repository` check on every mutation |
| Maintainer approves, then the issue is edited | Live issue re-fetched; `updated_at` and fingerprint compared; `409 stale_issue`, nothing written |
| Double-click executes twice | Idempotency key + unique constraint on `action_executions` |
| Stale approval executed days later | `expires_at` on every proposal; expired approvals refused |
| Rejected proposal resurrected | `REJECTED` is terminal; executor refuses before any client is built |
| Approver tries to close/assign via an "action" | Allowlist: only `add_label` and `post_comment` exist |
| Prompt injection in an issue body | LLM has no write path; output schema-validated |
| Secret leaked in logs or audit | Never logged; audit detail redacted by key pattern |
| Label spam from a noisy model | Category label only when `auto_triaged` and label exists in the repo; Question/Support never labelled from model output alone |

## What is not covered

- **No server-side session revocation list.** Revoking a session before its TTL relies on removing
  the login from `ALLOWED_MAINTAINERS` or discarding the token. A stolen unexpired session token
  remains valid until expiry (default 8 h) — shorten `SESSION_TTL_MINUTES` if that matters.
- **In-memory rate limiting.** Not shared across workers or restarts; it is abuse protection only.
- **OAuth state is a double-submit cookie, not a server-side nonce table.** `GET /auth/github/authorize`
  sets a random `hawkeye_oauth_state` HttpOnly cookie (10 min) and puts the same value in the
  `state` query parameter; the callback requires the two to match. That stops callback CSRF; it does
  not stop a replay of a captured `code` inside GitHub's own code lifetime, and it is not
  one-time-use server-side.
- **No audit log shipping.** `audit_events` is a database table. Tamper-resistance is the absence of
  any update/delete endpoint; there is no WORM storage or hash chain.
- **Single tenant by allowlist.** There is one `ALLOWED_MAINTAINERS` list, not per-organisation RBAC.
- **Secrets in environment variables** rather than a KMS. On Render Free that is the available
  mechanism.
- **No penetration test.** The controls above are unit- and integration-tested (signature, CSRF,
  allowlist, state machine, stale issue, idempotency), not third-party audited.

## Test map

| Control | Tests |
| --- | --- |
| Signature valid/invalid/missing, fail-closed | `tests/test_webhook.py` |
| Delivery dedupe, PR rejection, event filtering | `tests/test_webhook.py` |
| Session signing, expiry, allowlist, CSRF, origin | `tests/test_auth.py` |
| Bearer transport still requires CSRF | `tests/test_session_transport.py` |
| State machine, terminal states, expiry, rejection | `tests/test_approvals.py` |
| Preflight, allowlist, stale issue, idempotency, GitHub failure | `tests/test_executor.py` |
| Priority rules and clarification questions | `tests/test_intelligence.py` |
| Schema, migrations, URL handling, activity order | `tests/test_persistence.py` |
| Full Definition-of-Done walkthrough | `tests/test_mvp_acceptance.py` |
