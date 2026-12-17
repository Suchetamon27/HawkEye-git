# Deployment — Render Free (API) and Vercel Hobby (web)

Configuration only: `render.yaml`, `apps/web/vercel.json`, `.python-version` and `.env.example`. Nothing here creates or changes cloud resources by itself.

## What changed with approved automation

The API now persists to a database and can write to GitHub after maintainer approval. Both are
optional at deploy time:

- **No `DATABASE_URL`** → SQLite file (fine for a local demo; on Render Free the disk is ephemeral, so
  every deploy starts from an empty database).
- **No `GITHUB_APP_ID` / private key / webhook secret** → the webhook fails closed (no signature can
  be verified) and execution is refused. `/auth/me` reports which capabilities are off, and the UI
  says so. All pre-existing read-only routes keep working.

## API on Render Free

`render.yaml` is a Render Blueprint for one free Python web service:

- Python 3.11 from `/.python-version` (Render's default is newer; CI uses 3.11).
- Build: `pip install -r services/api/requirements.txt` (runtime dependencies only).
- Start: `cd services/api && uvicorn src.main:app --host 0.0.0.0 --port $PORT --workers 1`. One worker, so only one copy of the model, duplicate index and rate limiter is in memory.
- Health check: `/health` — unchanged, and it never touches the database or GitHub, so a database outage cannot make Render kill a healthy service.
- **Schema**: run `alembic upgrade head` from `services/api` once per environment (locally, or as a
  Render pre-deploy/job command). The API does not auto-create tables on boot for a database that was
  configured explicitly, so a production schema change is always a reviewed migration file.

Environment variables (all documented with examples in [`.env.example`](../.env.example)):

| Variable | Required for | Notes |
| --- | --- | --- |
| `CORS_ORIGINS` | always | the Vercel origin, comma-separated |
| `FRONTEND_ORIGIN` | OAuth sign-in | same origin; used for the post-login redirect |
| `DATABASE_URL` | the approval features | `postgresql+psycopg://…` in production. Unset → SQLite file |
| `GITHUB_WEBHOOK_SECRET` | receiving webhooks | no secret → every delivery is rejected (fail closed) |
| `GITHUB_APP_ID`, `GITHUB_PRIVATE_KEY_PATH` or `GITHUB_PRIVATE_KEY` | executing approved actions | without them proposals are created but execution is refused |
| `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET` | maintainer sign-in | or `AUTH_DEV_LOGIN=1` for local only |
| `SESSION_SECRET` | maintainer sign-in | no secret → login disabled, never a default |
| `ALLOWED_MAINTAINERS` | authorisation | `alice:frappe/erpnext, bob` |
| `LLM_API_KEY` (+ `LLM_BASE_URL`, `LLM_MODEL`) | optional prose | unset = deterministic templates, LLM off |
| `GITHUB_TOKEN` | the older read-only routes | read-only PAT; never used for writes |
| `COOKIE_SECURE`, `COOKIE_SAMESITE` | cross-site cookies | `auto`/`lax` defaults; `none` requires Secure |
| `EXECUTOR_DRY_RUN` | demos | records executions without calling GitHub; keep off in production |

`API_BASE_URL` (e.g. `https://hawkeye-git-api.onrender.com`) is used only to build the OAuth
callback URL.

Render Free spins the service down after 15 minutes without traffic. The first request after that
waits for a cold start; the web app shows "Waking up inference engine..." after 4 seconds and times
out after 60 seconds. The filesystem is ephemeral, so every artifact the API needs is committed, and
a SQLite database does not survive a redeploy.

### PostgreSQL (opt-in)

1. Create a Postgres instance (Render offers a small free one) and copy its connection URL,
   rewriting the scheme to `postgresql+psycopg://`.
2. Install `psycopg[binary]` in that environment. It is deliberately left out of
   `requirements.txt` (SQLite needs no driver) and only commented in `requirements-dev.txt`) so
   the free-tier build does not carry a driver it does not use.
3. Set `DATABASE_URL` and run `alembic upgrade head`.
4. No code change is needed: `src/persistence/database.py` selects the dialect from the URL.

No database is provisioned by this repository.

## Web on Vercel Hobby

Import the repository in Vercel and set **Root Directory** to `apps/web`. `vercel.json` sets the Vite framework preset, `npm ci`, `npm run build` and output directory `dist`. Set `VITE_API_BASE_URL` to the Render service URL (for example `https://hawkeye-git-api.onrender.com`) before the build, because Vite embeds it at build time. It is the only `VITE_` variable and it is not a secret.

Cross-site cookies: if the web app and API are on different sites, set `COOKIE_SAMESITE=none`
(which is only honoured together with `COOKIE_SECURE=1` / an HTTPS origin), or rely on the bearer
session token that `GET /auth/me` returns — the web app sends it automatically as
`Authorization: Bearer …` and still requires the CSRF token for mutations.

## Committed artifacts

| File | Size (bytes) | SHA-256 |
| --- | --- | --- |
| `artifacts/triage_model_v1.joblib` | 11,733,771 | `4647fcd35bb36a5966f1017af06f21a331ff2a1c169513f94e19ca89cc56b638` |
| `artifacts/duplicate_index_v1.joblib` | 9,532,521 | `3427f8b383c5f665b5f09774578fe998472e056b90686d9e6bcac17e9241d436` |

The model hash is checked on load against `artifacts/triage_model_v1.json`. The duplicate index was built by `ml/training/build_duplicate_index.py` from the raw snapshot v1 (9,301 issues, 100,000 features); rebuilding it gives an identical vocabulary and matrix. It contains TF-IDF vectors and a vocabulary derived from public issue text, plus issue URLs. `/model/metrics` lists its SHA-256 under `sources`.

The Phase 1/2 dataset (`e5f8f219…`) and manifest (`f0ea4bec…`) hashes are unchanged. Nothing in
Phases 4–5 retrained, regenerated or edited any artifact.

## Smoke checklist after a deploy

1. `GET /health` → `{"status":"ok"}`.
2. `GET /model` → `model_version` and the artifact hash above; `GET /model/metrics` → `calibrated_linear_svc`.
3. `GET /auth/me` → `capabilities` reflects the environment variables you set (booleans only).
4. `alembic upgrade head` → `alembic current` shows `0001`.
5. Send a signed test webhook → `GET /webhooks/deliveries` shows it `signature_verified: true`.
6. Sign in → open Approvals → approve one action → execute → the label/comment appears on the issue
   and `GET /activity` records `approval.execute_requested` then `github.executed`.
