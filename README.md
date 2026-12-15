# HawkEye-git

HawkEye-git is an open-source foundation for explainable GitHub issue
auto-triage, built for the DOOMSNIGHT 2026 ML Sprint. The primary demo
repository is [`frappe/erpnext`](https://github.com/frappe/erpnext). It has a
versioned triage model with human-review abstention, rules-based urgency,
missing-information checks, an experimental duplicate search, read-only GitHub
issue fetching, and a maintainer workspace. See
[docs/PHASE2_REPORT.md](docs/PHASE2_REPORT.md) and
[docs/PHASE3_REPORT.md](docs/PHASE3_REPORT.md).

## Architecture

```text
apps/web/             React, TypeScript, Vite, Tailwind CSS, Vitest
services/api/         FastAPI health endpoint and Pytest smoke test
ml/data/              Dataset preparation package placeholder
ml/training/          Model training package placeholder
ml/evaluation/        Model evaluation package placeholder
data/sample/           Curated small sample data (when added)
artifacts/             Versioned joblib models (when added)
tests/                 Test layout documentation
docs/PROJECT_BRIEF.md  Scope, evaluation rules, and phased plan
```

See [docs/PROJECT_BRIEF.md](docs/PROJECT_BRIEF.md) for the architecture and
planned phases.

## Zero-cost stack

| Layer | Technology | Target hosting |
| --- | --- | --- |
| Frontend | React, TypeScript, Vite, Tailwind CSS, lucide-react | Vercel Hobby |
| API | Python 3.11+, FastAPI, scikit-learn (planned) | Render Free (512 MB RAM) |
| Modeling (planned) | TF-IDF, Logistic Regression/calibrated LinearSVC, cosine similarity | CPU only |

## Run locally

Run the API and frontend in separate terminals. CI uses Python 3.11 and
Node.js 24; use the same versions locally.

### API

```bash
cd services/api
python -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt  # runtime-only: requirements.txt
uvicorn src.main:app --reload --port 8000
```

The health endpoint is available at <http://localhost:8000/health>.

Optional environment variables:

| Variable | Purpose |
| --- | --- |
| `GITHUB_TOKEN` | Read-only fine-grained PAT for higher GitHub rate limits. Server-side only; without it, anonymous limits apply. |
| `CORS_ORIGINS` | Comma-separated allowed frontend origins. Defaults to local Vite ports 5173, 5174 and 4173. |

### Web

```bash
cd apps/web
npm ci
npm run dev
```

The frontend defaults to `http://localhost:8000` for the API. To use another
API URL, set `VITE_API_BASE_URL` before starting Vite, for example:

```bash
VITE_API_BASE_URL=http://localhost:8000 npm run dev
```

## Deploy

The API deploys to Render Free from `render.yaml` and the web app to Vercel Hobby
from `apps/web` (`vercel.json`). See [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)
for environment variables and committed artifact hashes.

## Tests and build

Run these commands from the corresponding app directory:

```bash
# services/api
python -m pytest -q

# apps/web
npm test
npm run build
```
