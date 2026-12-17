# GitHub App setup

This is the one-time setup that connects a GitHub App to HawkEye so that webhooks arrive and the
executor can write approved labels and comments. Nothing here is automated: every step is a manual
action in your own GitHub account. No credentials are committed; they go into environment variables.

If you only want to run the app locally with mocks, skip to [Local development](#local-development)
— the test suite uses a fake GitHub client and needs none of this.

## 1. Create the App

GitHub → **Settings → Developer settings → GitHub Apps → New GitHub App**
(an organisation can own the App instead; the steps are the same).

| Field | Value |
| --- | --- |
| GitHub App name | e.g. `HawkEye Triage (<your name>)` — must be globally unique |
| Homepage URL | your web app URL (or `https://github.com/<you>/HawkEye-git` while developing) |
| Webhook | **Active** |
| Webhook URL | `https://<your-api-host>/webhooks/github` (locally, a forwarded tunnel such as `https://<id>.ngrok.app/webhooks/github`) |
| Webhook secret | a long random string — this becomes `GITHUB_WEBHOOK_SECRET` |
| Repository permissions | **Issues: Read and write** (labels *and* comments both use this), **Metadata: Read-only** |
| Subscribe to events | **Issues** only |
| Where can this App be installed? | "Only on this account" is fine |
| User authorization | not required for webhooks; enable **Request user authorization (OAuth) during installation** only if you want to use the same App for maintainer sign-in |

Do **not** add `Contents`, `Pull requests`, `Administration`, `Members` or `Actions`. HawkEye cannot
use them and the security model assumes they are absent.

> **Why Issues: write?** The executor's entire allowlist is `add_label` and `post_comment`. Both are
> Issues-permission endpoints. Everything else the App could do is unreachable from the code.

After creating the App, on its settings page:

1. Note the **App ID** → `GITHUB_APP_ID`.
2. **Generate a private key** → downloads a `.pem`. Store it outside the repository, e.g.
   `~/.config/hawkeye/hawkeye-app.pem`, and set `GITHUB_PRIVATE_KEY_PATH` to that path. On a host
   without writable disk (Render Free), paste the PEM into `GITHUB_PRIVATE_KEY` with literal `\n`
   escapes instead.
3. Note the **Webhook secret** you entered → `GITHUB_WEBHOOK_SECRET`.

## 2. Install the App on the target repository

App settings → **Install App** → choose the account → **Only select repositories** →
`frappe/erpnext` (or whichever repository you want HawkEye to triage). Install.

The installation id appears in the URL right after installing:
`https://github.com/settings/installations/<INSTALLATION_ID>`. HawkEye reads the installation id
from each webhook payload (`installation.id`) and stores it on the repository row, so you normally
do not need to paste it anywhere. If you want to restrict which installations are accepted, set
`ALLOWED_INSTALLATIONS=<id>,<id>` — anything else is ignored and audited.

The App must be installed on the repository for the **write** client to work. Without an
installation, proposals are still created, but execution is refused with
`409 installation_missing`.

## 3. Maintainer sign-in (choose one or both)

### GitHub OAuth (production)

Create a separate **OAuth App** (Settings → Developer settings → OAuth Apps → New OAuth App), or use
the GitHub App's own user-authorization flow:

| Field | Value |
| --- | --- |
| Homepage URL | your web app URL |
| Authorization callback URL | `https://<your-api-host>/auth/github/callback` |

Set `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET`, and `API_BASE_URL=https://<your-api-host>` (used to
build the callback URL). Then on the web app, **Sign in with GitHub** appears. The login is accepted
only if it is in `ALLOWED_MAINTAINERS`.

### Allowlist dev login (local only)

```bash
AUTH_DEV_LOGIN=1
ALLOWED_MAINTAINERS=your-github-login
SESSION_SECRET=$(python -c "import secrets;print(secrets.token_urlsafe(48))")
```

`POST /auth/login {"login":"your-github-login"}` then signs you in without GitHub. Unset
`AUTH_DEV_LOGIN` anywhere real.

### Repository scoping

`ALLOWED_MAINTAINERS` accepts per-login repository scopes:

```text
alice:frappe/erpnext, bob:frappe/erpnext+frappe/helpdesk, carol
```

`alice` may only act on `frappe/erpnext`; `carol` (no suffix) may act on any repository HawkEye has
seen. Logins are case-insensitive.

## 4. Environment variables

Set these on the API host (see `.env.example` for the full annotated list):

```text
DATABASE_URL=postgresql+psycopg://user:pass@host:5432/hawkeye   # omit for SQLite locally
GITHUB_APP_ID=123456
GITHUB_PRIVATE_KEY_PATH=/path/to/hawkeye-app.pem                 # or GITHUB_PRIVATE_KEY
GITHUB_WEBHOOK_SECRET=<the secret you typed into the App>
GITHUB_CLIENT_ID=<oauth app id>                                  # optional, for OAuth sign-in
GITHUB_CLIENT_SECRET=<oauth app secret>                          # optional
SESSION_SECRET=<random 48-byte string>
ALLOWED_MAINTAINERS=your-github-login
FRONTEND_ORIGIN=https://<your-web-app>
LLM_API_KEY=                                                     # leave empty to keep the LLM off
```

Then run the migrations (from `services/api`):

```bash
alembic upgrade head
```

and check `GET /auth/me` → `capabilities`: `webhook_signature_verification`,
`github_app_authentication` and `github_oauth_login`/`allowlist_login` should be `true`. That
endpoint returns booleans only.

## 5. Verify the wiring

1. **Webhook**: on the App's **Advanced** tab, a successful recent delivery shows `200`. In
   HawkEye, `GET /webhooks/deliveries` should list the delivery with `signature_verified: true` and
   `status: processed`; `GET /activity` should show `webhook.signature_rejected` never appeared for
   real deliveries.
2. **Proposal**: open a test issue in the installed repository. Within a few seconds `GET /queue`
   should show it with a `PENDING` proposal and `GET /approvals` should have one item.
3. **Approval + execution**: sign in as an allowlisted maintainer, open Approvals, tick one action,
   **Approve**, then **Execute approved actions**. The issue on GitHub now carries that one label (or
   comment). `GET /activity` shows `approval.execute_requested` followed by `github.executed`.
4. **Refusal paths**: edit the issue after approving but before executing → execution returns
   `409 stale_issue` and nothing is written. Reject a proposal → no execute button and the API
   refuses with `409 rejected`.

If the webhook URL is wrong, GitHub shows a redelivery option on the delivery page; the signature
check means a redelivery of the same `X-GitHub-Delivery` id is treated as `duplicate` and skipped if
it already succeeded.

## Local development

Run the API and web app with no GitHub App at all:

```bash
cd services/api
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
AUTH_DEV_LOGIN=1 ALLOWED_MAINTAINERS=maintainer SESSION_SECRET=dev-secret \
  uvicorn src.main:app --reload --port 8000
```

- `GET /auth/me` reports `github_app_authentication: false` and `webhook_signature_verification:
  false`, so the UI tells you nothing will be written.
- The maintainer views still work against the local SQLite database. Executing an approved action is
  refused with `409 github_app_not_configured` (or `409 installation_missing` when the event carried
  no installation id), nothing is written, and the refusal is audited as
  `approval.execute_refused`.
- `EXECUTOR_DRY_RUN=1` lets a demo run the whole approval → execute path **without** any GitHub
  call, and with no App id, private key or webhook secret set: the live re-read is skipped, each
  approved action is recorded as `skipped_already_applied` with `note: dry_run_executor_enabled`, and
  the proposal ends in `EXECUTED` (nothing failed), so the audit trail shows the full flow. You still
  need `GITHUB_WEBHOOK_SECRET` to feed it a signed webhook. It is a demo/load-test switch, not a substitute for the allowlist,
  and must be off in production.
- To exercise the webhook locally, sign a payload yourself with the same HMAC the tests use:

```bash
SECRET=local-secret
BODY='{"action":"opened","issue":{"number":1,"title":"Crash on submit","body":"It fails"},...}'
SIG="sha256=$(printf '%s' "$BODY" | openssl dgst -sha256 -hmac "$SECRET" | sed 's/^.* //')"
curl -X POST localhost:8000/webhooks/github \
  -H "X-GitHub-Event: issues" -H "X-GitHub-Delivery: local-1" \
  -H "X-Hub-Signature-256: $SIG" -H 'Content-Type: application/json' -d "$BODY"
```

(The test suite does exactly this with `tests/automation_conftest.py`.)

## Credentials you must never commit

`GITHUB_PRIVATE_KEY` / the `.pem`, `GITHUB_WEBHOOK_SECRET`, `GITHUB_CLIENT_SECRET`,
`SESSION_SECRET`, `LLM_API_KEY`, `DATABASE_URL` with a password, and `GITHUB_TOKEN`. None has a
`VITE_` prefix; none is ever returned by an API response.
