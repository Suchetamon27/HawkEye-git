# HawkEye-git

HawkEye-git is an open-source foundation for explainable GitHub issue
auto-triage, built for the DOOMSNIGHT 2026 ML Sprint. The primary demo
repository is [`frappe/erpnext`](https://github.com/frappe/erpnext). The current
Phase 0 scaffold contains only the web shell, API health check, project
documentation, and smoke tests; it does not fetch issues or make predictions.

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

## Tests and build

Run these commands from the corresponding app directory:

```bash
# services/api
python -m pytest -q

# apps/web
npm test
npm run build
```
