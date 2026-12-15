# Deployment — Render Free (API) and Vercel Hobby (web)

Configuration only: `render.yaml`, `apps/web/vercel.json` and `.python-version`. Nothing here creates or changes cloud resources by itself.

## API on Render Free

`render.yaml` is a Render Blueprint for one free Python web service:

- Python 3.11 from `/.python-version` (Render's default is newer; CI uses 3.11).
- Build: `pip install -r services/api/requirements.txt` (runtime dependencies only).
- Start: `cd services/api && uvicorn src.main:app --host 0.0.0.0 --port $PORT --workers 1`. One worker, so only one copy of the model and duplicate index is in memory.
- Health check: `/health`.
- Environment variables, set in the Render dashboard:
  - `CORS_ORIGINS`: the Vercel origin, for example `https://<project>.vercel.app`. Comma-separate several origins.
  - `GITHUB_TOKEN` (optional): a read-only fine-grained PAT. Without it, GitHub's anonymous rate limit applies (60 requests per hour per server IP).

Render Free spins the service down after 15 minutes without traffic. The first request after that waits for a cold start; the web app shows "Waking up inference engine..." after 4 seconds and times out after 60 seconds. The filesystem is ephemeral, so every artifact the API needs is committed.

## Web on Vercel Hobby

Import the repository in Vercel and set **Root Directory** to `apps/web`. `vercel.json` sets the Vite framework preset, `npm ci`, `npm run build` and output directory `dist`. Set `VITE_API_BASE_URL` to the Render service URL (for example `https://hawkeye-git-api.onrender.com`) before the build, because Vite embeds it at build time.

## Committed artifacts

| File | Size (bytes) | SHA-256 |
| --- | --- | --- |
| `artifacts/triage_model_v1.joblib` | 11,733,771 | `4647fcd35bb36a5966f1017af06f21a331ff2a1c169513f94e19ca89cc56b638` |
| `artifacts/duplicate_index_v1.joblib` | 9,532,521 | `3427f8b383c5f665b5f09774578fe998472e056b90686d9e6bcac17e9241d436` |

The model hash is checked on load against `artifacts/triage_model_v1.json`. The duplicate index was built by `ml/training/build_duplicate_index.py` from the raw snapshot v1 (9,301 issues, 100,000 features); rebuilding it gives an identical vocabulary and matrix. It contains TF-IDF vectors and a vocabulary derived from public issue text, plus issue URLs. `/model/metrics` lists its SHA-256 under `sources`.

The Phase 1/2 dataset (`e5f8f219…`) and manifest (`f0ea4bec…`) hashes are unchanged.
