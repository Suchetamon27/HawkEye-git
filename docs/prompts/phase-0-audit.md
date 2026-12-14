# HAWKEYE-GIT — PHASE 0: EMPIRICAL DATASET & REPO FEASIBILITY AUDIT

You are the Lead ML Engineer for **HawkEye-git** (DOOMSNIGHT 2026 ML Sprint — Tier 3: Open-source GitHub Issue Auto-Triage).

This is a **short, budget-strict, empirical audit session**. Our tech stack and architecture are ALREADY LOCKED (React/TS/Vite/Tailwind on Vercel Hobby; Python/FastAPI + CPU-only scikit-learn TF-IDF/LogReg/Calibrated LinearSVC/Cosine Similarity on Render Free 512 MB RAM; bundled snapshot + live 50–100 issue cap; zero paid APIs/GPUs/DBs). **Do NOT waste tokens re-evaluating or re-summarizing the locked stack.**

Your ONLY goal is to verify the unknown empirical facts about our repository state and target GitHub datasets using lightweight, rate-limit-safe GitHub API probes, commit the audit script and report on a feature branch, and stop for approval.

---

## 1. Hard Budget & Operational Guardrails
- Target a single fast, focused session. Do NOT install frontend packages, ML frameworks, or full dependencies. Use Python stdlib (`urllib.request`, `json`) or `requests`/`httpx` if already installed.
- Do NOT modify `main` directly. Work on a new branch: `audit/phase-0-dataset-feasibility`.
- Do NOT start large-scale scraping, model training, or UI/API implementation.
- Check whether `GITHUB_TOKEN` exists in the environment:
  - Always print remaining GitHub API rate-limit headers (`X-RateLimit-Remaining`, `X-RateLimit-Reset`).
  - **Adaptive API call budget:** the default hard cap is **35 total GitHub API requests** for the session (**20** if unauthenticated), configurable with `--max-calls`. Count every request, including retries, pagination, template-file fetches, and pre-flight `/rate_limit` checks.
  - **Plan before executing:** after the label inventory, build the full list of planned calls (label probes, per-class probes, template files, samples, conditional fallback) and print the planned total against the remaining budget *before* executing it. Do not assume a fixed number of calls covers every label and fallback probe.
  - **Prioritise and stop before the cap:** execute planned calls in priority order (primary repo first, then strict per-class counts, then per-label counts, then supplements, then fallback). Never issue a call that would exceed the cap, and stop if the remaining rate limit drops below 10 (search: below 2).
  - **Report incomplete checks honestly:** every planned-but-skipped call must appear in the raw summary and the report as `not executed (budget)` — never fill it with an estimate.
- Never fabricate statistics, label counts, or issue examples. Every number in your report must come directly from API output saved in this session.

---

## 2. Tasks to Execute (In Order)

### Task A — Inspect Current Repository State
1. Inspect the local git history, branches, directory tree, and any existing scaffolding files (e.g., from Copilot Jumpstart).
2. Note whether `apps/web`, `services/api`, `ml/`, `AGENTS.md`, or CI workflows already exist on `main` or in open branches/PRs so we know whether Phase 0 scaffolding is already done.

### Task B — Build & Run Lightweight Audit Script (`ml/data/audit_repos.py`)
Write a clean, reusable, rate-limit-aware Python script `ml/data/audit_repos.py` and run it against the primary candidate repositories:
- Primary demo repo: `frappe/erpnext`
- Candidate supplements: `frappe/frappe`, `frappe/helpdesk`

Using **lightweight endpoints** (NOT full pagination dumps):
1. **Raw label inventory:** Fetch `GET /repos/{owner}/{repo}/labels?per_page=100` (1 call per repo) to list all repository labels and descriptions.
2. **Class-count probes via GitHub Search API** (`per_page=1`; Search returns `total_count` in 1 call; respect the Search limit of 30 req/min authenticated or 10 req/min unauthenticated and sleep between calls):
   - **Per-label counts (overlapping):** `q=repo:{owner}/{repo} is:issue label:"{label}"` for candidate labels related to Bug, Feature/Enhancement, Documentation, Question/Support, Priority/Severity, and Duplicate. One issue can carry several labels, so these counts overlap and **must not be summed or treated as unique examples**.
   - **Unique issues per class after the strict mapping:** one query per class combining that class's strict labels with OR and excluding every other class's strict labels, e.g. `q=repo:{owner}/{repo} is:issue label:"bug","type: bug" -label:"enhancement" -label:"documentation" ...`. This counts each issue at most once and drops multi-class (conflicting) issues. Use `sort=created&order=asc` so the same call also yields the earliest issue date for the class. If a class has no strict label in a repo, record 0 without a call.
3. **Sample quality check:** Fetch **1 page** of recent issues with `GET /repos/{owner}/{repo}/issues?state=all&sort=created&direction=desc&per_page=100` (set all four parameters explicitly so the audit is reproducible, even where they match API defaults) from `frappe/erpnext` (and 1 page from any strong secondary candidate if rate limit permits), strictly filtering out PRs (`"pull_request" not in item`). Measure on the real non-PR sample:
   - Non-PR issue count vs. PR count in that page.
   - Percentage with empty or very short bodies (`< 50` chars).
   - Percentage with zero labels vs. unmappable/module-only labels.
   - Date span covered and presence of duplicate markers (labels like `duplicate` or body/title patterns referencing `#\d+`).
4. **Issue template inspection:** List `GET /repos/frappe/erpnext/contents/.github/ISSUE_TEMPLATE` (1 call), then **fetch and inspect each relevant template file** (issue forms `*.yml`/`*.yaml`, Markdown templates `*.md`, and `config.yml`; 1 call each, counted in the budget). Directory names alone do not reveal required fields. Record, per template, every field label/heading and whether it is marked `required` (used later for our deterministic missing-information detector).
5. **Conditional Fallback Check (ONLY if Frappe trio fails balance threshold):**
   If across `frappe/erpnext`, `frappe/frappe`, and `frappe/helpdesk` combined, **any** of the 4 target classes (`Bug`, `Feature Request`, `Documentation`, `Question/Support`) has **< 100 unique issues after the strict mapping** (not per-label overlapping counts), run the exact same lightweight `/labels` + Search `total_count` check on **2–3 fallback public OSS repositories** known for clean 4-class triage labels (e.g., `fastapi/fastapi`, `vitejs/vite`, or `scikit-learn/scikit-learn`) so the owner can choose between:
   - Option 1: Strict Frappe-only taxonomy (adjusting classes to what Frappe actually supports), OR
   - Option 2: Multi-repo training corpus with `frappe/erpnext` as primary demo + repository-held-out generalization test.

### Task C — Write Evidence-Backed Audit Report (`docs/DATASET_AUDIT.md`)
Commit `ml/data/audit_repos.py`, raw summary JSON (`docs/audit_raw_summary.json`), and a concise `docs/DATASET_AUDIT.md` containing ONLY empirical findings and actionable ML design decisions:

1. **Repo State Check:** What already exists in `HawkEye-git` (and whether Phase 0 scaffolding is already complete or still needed).
2. **Per-Repo Label Audit Table:** Repo, total non-PR issues, raw labels found, per-label Search API `total_count` for candidate taxonomy labels (**explicitly marked as overlapping counts**), unique issues per class after the strict mapping, priority/severity label availability, and duplicate label/reference availability. Mark any check that was not executed because of the budget.
3. **Proposed Label-Mapping Table (Strict, No Guessing):**
   - Exact `raw_label -> target_class` mapping.
   - Explicit list of excluded/ambiguous labels (module, version, status, workflow labels) that will NOT enter supervised training.
   - Explicit verdict on whether `Documentation` and `Question/Support` are viable on Frappe alone or need fallback options.
4. **Leakage & Split Specification (Concrete Schema):**
   - Exact creation-time feature fields (`title`, cleaned initial `body`, permitted creation-time metadata) vs. explicitly prohibited post-creation fields.
   - **Labels may be training targets, but never prediction-time input features.** Mapped labels are used only to build `y`; no label (taxonomy, module, priority, status, or `duplicate`) may enter `X`, because labels are mostly applied by maintainers after creation.
   - Prohibited as input features: `labels`, `comments`, `state`, `closed_at`, `reactions`, and `assignee`. **`assignee`** is prohibited because the API only returns the *current* assignee, which is usually set by maintainers during triage, often after creation; it is **treated as unavailable at prediction time unless its creation-time value is independently captured** (e.g., reconstructed from the issue timeline's `assigned` events with timestamps at or before `created_at`).
   - **Data sufficiency first:** report usable (strict-mapped, unique) counts per class and the date coverage per class and per repo. **Only propose a chronological 70/15/15 split if it leaves enough examples in every class** (default threshold: at least 30 issues per class in each of validation and test, i.e. at least 200 per class overall); otherwise state that it is not viable and propose alternatives (merge or drop classes, add sources, or time-aware cross-validation).
   - Near-duplicate leakage removal strategy + whether a repository-held-out experiment is feasible based on actual counts.
5. **Duplicate Retrieval Ground-Truth Feasibility:** Actual count of `duplicate`-labeled issues or cross-referenced duplicate candidates found, plus a realistic plan for Precision@5, Recall@5, and MRR evaluation (including manual positive + hard-negative verification pairs if raw labels are sparse).
6. **Priority & Missing-Info Design Inputs:**
   - Whether historical priority/severity labels exist reliably (if not, confirm explainable urgency scoring—not supervised ML).
   - Exact template fields discovered by fetching each file in `frappe/erpnext/.github/ISSUE_TEMPLATE` (per template: field label, type, required flag) to drive deterministic missing-information checks.
7. **Top 5 Concrete Risks & Owner Decisions Needed:** Short, numbered decisions (e.g., Frappe-only vs. multi-repo corpus; 3-class vs. 4-class; target dataset size for Phase 1).

---

## 3. Git & Final Response Rules
1. Push branch `audit/phase-0-dataset-feasibility` and open a draft Pull Request titled `audit: Phase 0 empirical dataset & repo feasibility`.
2. In your final chat response, keep it tight and structured:
   - **Go / Conditional-Go Verdict** (1–2 sentences)
   - **Key Empirical Findings Table** (real counts from `docs/audit_raw_summary.json`; per-label counts labelled as overlapping, unique strict-mapped counts per class shown separately)
   - **API budget used** (planned vs. executed calls) and any checks left incomplete
   - **Top 3 Decisions Required From Owner** (with clear Option A / Option B choices)
   - **Exact Files Committed & PR Link**
   - **Recommended Phase 1 Scope** (3–5 bullets)
3. **STOP after opening the PR and presenting the summary.** Do NOT start Phase 1 implementation until explicit owner approval.
