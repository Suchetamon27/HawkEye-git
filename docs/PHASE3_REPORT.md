# Phase 3 — Maintainer workspace and read-only GitHub integration

Scope as authorised by the owner on 2026-12-15. No retraining, no dataset or artifact changes, no GitHub writes, no deployment.

> **Superseded in part.** The owner later approved a narrow, human-approved GitHub write path
> (Phases 1–5 of the approved-automation work). The read-only routes described below are unchanged and
> still read-only, and the snapshot/live queue described here is still shipped (now labelled
> "Snapshot & Live Queue"). The claim that HawkEye never mutates GitHub no longer holds: it can add a
> category/priority label or post a triage comment **after an explicit per-action maintainer
> approval**. See [APPROVED_AUTOMATION_DESIGN.md](APPROVED_AUTOMATION_DESIGN.md),
> [SECURITY_MODEL.md](SECURITY_MODEL.md) and [PHASE5_REPORT.md](PHASE5_REPORT.md).

## API additions (additive; existing routes unchanged)

| Route | What it does |
| --- | --- |
| `GET /demo/issues?limit=25&offset=0&triage=false` | Serves the committed snapshot `data/sample/erpnext_open_issues_v1.json`. With `triage=true` each issue is scored by the loaded model, through the same code path as `POST /triage`. `limit` is capped at 30. |
| `GET /github/issue?url=` | Accepts only `https://github.com/{owner}/{repo}/issues/{n}`. With `GITHUB_TOKEN` set, a second GET checks the repository, so issues in private repositories are never returned (404); anonymous requests can only see public repositories and make one GET. Pull requests are rejected (422). A transferred issue is reported under its current repository. |
| `GET /github/repo-issues?repo=&limit=25&triage=false` | One GitHub Search call: `repo:{owner}/{repo} is:issue is:open is:public`, newest first, `limit` capped at 30. PRs are dropped. |
| `GET /model/metrics` | Built from committed files only: `artifacts/triage_model_v1.json`, `docs/phase1/baseline_metrics.json`, `docs/phase2/duplicate_prototype.json`. Returns each file's SHA-256 for provenance. |

- **GitHub client** (`services/api/src/github_read.py`): stdlib `urllib.request`, run with `asyncio.to_thread`, 10 s timeout, GET only. `GITHUB_TOKEN` is optional and only sent as a request header. Errors: 404/410 → 404; Search 422 (unknown repo) → 404; rate limit (429, or 403 with `X-RateLimit-Remaining: 0`) → 429 with `Retry-After`; other 403 → 403; bad token or network failure → 502.
- **CORS**: `CORS_ORIGINS` (comma-separated) or the local Vite defaults.
- **Model lifecycle**: the existing locked singleton is now also warmed in the FastAPI lifespan, so the first request does not pay the load. A test checks the model loads once across requests.
- **Completeness**: `missing_information` gains a `checks` list (`present` / `missing` / `not_applicable` per field). The checks themselves and the existing keys are unchanged.

## Demo snapshot

- 30 newest open `frappe/erpnext` issues, fetched with one Search call on 2026-12-15 by `services/api/scripts/build_demo_sample.py` (refuses to overwrite without `--overwrite`).
- Labels are not stored. Each issue records `phase1_split`: 24 of the 30 are in the Phase 1 **test** split, 6 are newer than the snapshot. The queue marks them. The model was evaluated, not trained, on those 24.

## Workspace (`apps/web`)

- **Issue Analyzer**: manual entry or GitHub issue URL. Four sample inputs written for the demo (not dataset issues) are sent to the live API on click. Cards: review banner and warnings, classification with top-5 terms, rules-based urgency with matched text, completeness, experimental duplicate candidates, and a deterministic advisory next action.
- **Triage Queue**: the snapshot (scored on load) or 25 live issues from any public repository. Filters and counts are computed from the returned model outputs.
- **Model Evidence**: every number comes from `/model/metrics`.
- **Resilience**: 60 s request timeout, one request at a time per action, "Waking up inference engine..." after 4 s, and offline/timeout/HTTP error states with retry. On failure no result is shown.
- No new npm or pip dependencies.

## Known limitations

- The duplicate index is gitignored (built from the raw snapshot). Where it is absent the API returns `index_unavailable`, and the UI says so.
- The "inspect possible duplicate" advice uses a display cut-off of cosine ≥ 0.5. It is not validated.
- Question/Support is rarely the model's top class even for clear questions; the "Support question" sample was written so that it is, to show the abstention path.
- Live repositories outside the four training repositories get the existing `repository_not_in_training_corpus` warning; accuracy there is unknown.
