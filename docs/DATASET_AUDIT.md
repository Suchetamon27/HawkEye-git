# Phase 0 dataset & repository feasibility audit

All numbers below come from `docs/audit_raw_summary.json`, produced by
`python ml/data/audit_repos.py --max-calls 35 --pre-used 3` on 2026-12-14
(UTC) with an authenticated `GITHUB_TOKEN`. Prompt: `docs/prompts/phase-0-audit.md`.

**API budget:** 35 of 35 requests used: 3 before the script (`/rate_limit`,
CI run list, PR list) and 32 by the script. The script printed its plan before
each stage; the final plan had 88 more calls than the budget allowed, so those
checks were **not executed (budget)**. They are listed in
`incomplete_checks` and marked "n/e" below. No value here is estimated.
The run used commit `fe0b9f0`, which ran fallback probes before per-label
counts. The script now follows the prompt's order (primary per-label counts
before supplements and fallback), so a rerun fills those gaps first.

## 1. Repository state

| Item | State on `main` (commit `b19d92d`) |
| --- | --- |
| `apps/web` | React 19 + Vite 7 + Tailwind 4 status shell that calls `GET /health`. Vitest passes and the build works. |
| `services/api` | FastAPI `/health` endpoint with a Pytest smoke test |
| `ml/` | Empty placeholder packages (`data`, `training`, `evaluation`) |
| `AGENTS.md`, `docs/PROJECT_BRIEF.md` | Present |
| CI (`.github/workflows/ci.yml`) | `backend-test`, `frontend-test` and `frontend-build` are green on `main` |
| Open branches/PRs | Only the merged Copilot scaffold (#1) |

The Phase 0 scaffold is finished. Hygiene check: gitleaks found no secrets in
the history, there are no mock predictions, and `npm audit` reports 0
vulnerabilities. One defect: test-only and `uvicorn[standard]` packages were
in the API runtime requirements. That is fixed separately in PR #2.

## 2. Per-repo label audit

Per-label overlapping counts are **n/e (budget)** for every repo. The table
shows **unique issues per class after the strict mapping**. Each issue is
counted once. Issues whose labels map to more than one class are excluded.

| Repo | Non-PR issues (Search) | Raw labels | Bug | Feature Request | Documentation | Question/Support | Priority/severity labels | Duplicate label |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| frappe/erpnext | 20,230 (since 2011-06-08) | 201 | 8,640 | 2,935 | 52 | 163 | `critical`, `High/Medium/Low Priority` (counts n/e) | `duplicate` (count n/e) |
| frappe/frappe | 10,575 (since 2011-08-03) | 163 | 4,605 | 1,779 | 19 | 0 (no label) | `critical`, `urgent`, `High/Medium/Low priority`, `complexity: high` (n/e) | none |
| frappe/helpdesk | 1,352 (since 2022-01-27) | 52 | 362 | 206 | 1 | 3 | `priority`, `urgent`, `high/low priority` (n/e) | `duplicate` (n/e) |
| **Frappe trio** | 32,157 | — | **13,607** | **4,920** | **72** | **166** | — | — |
| vitejs/vite (fallback) | n/e | 64 | 0 (no strict label) | 332 | 281 | 0 (no label) | `p1`–`p5-*` (n/e) | `duplicate` (n/e) |
| fastapi/fastapi (fallback) | n/e | 83 | 114 | n/e | n/e | n/e | `p1`–`p4` (n/e) | `duplicate` (n/e) |
| scikit-learn (fallback) | n/e | 120 | n/e | n/e | n/e | n/e | `Blocker`, `High/Low Priority` (n/e) | none |

Earliest issue per class (`sort=created&order=asc`), frappe/erpnext: Bug
2013-06-05, Feature 2013-06-20, Documentation 2014-06-06, Question/Support
2014-09-27. The **latest** date per class was n/e (budget).

**Sample quality** (`/repos/frappe/erpnext/issues?state=all&sort=created&direction=desc&per_page=100`):
94 of the 100 records are PRs. Only 6 are issues, all created on 2026-12-14
and all labelled `bug`. None has an empty or short (<50 chars) body, a
duplicate label, or a "duplicate of #N" phrase. 4 of the 6 mention `#N`.
**A single recent page cannot measure issue quality on this repo.** Phase 1
must page further or use Search (`is:issue`). The frappe/frappe sample was
n/e.

## 3. Proposed strict label mapping

| Raw label (repo) | Target class |
| --- | --- |
| `bug` (erpnext, frappe, helpdesk, fastapi), `Bug` (scikit-learn) | Bug |
| `Enhancement`, `feature-request` (erpnext), `feature-request` (frappe), `enhancement`, `feature` (helpdesk, fastapi), `enhancement` (vite), `Enhancement`, `New Feature` (scikit-learn) | Feature Request |
| `documentation` (erpnext, frappe, helpdesk, vite), `docs` (fastapi), `Documentation` (scikit-learn) | Documentation |
| `question`, `support` (erpnext), `question` (helpdesk, fastapi), `Question` (scikit-learn) | Question/Support |

The rules are full-match regexes stored in `strict_mapping_rules`. Excluded
from supervised targets (as ambiguous):

- **erpnext:** `needs-docs`, `frappe-support`, `unsupported version`, `debug-gha`
- **frappe:** `add-docs`, `docs-pending`, `docs-required`, `update-docs`, `no-docs`, `help-wanted`, `frappe-support`, `browser-support`, `Multi-DB Support`
- **helpdesk:** `bug-fix`
- **vite:** `bug: upstream`, `feat: *`, `enhancement: pending triage`, `needs documentation`

All module, version, backport, status and workflow labels are also excluded:
186 in erpnext, 144 in frappe and 41 in helpdesk (full lists in the JSON).

**Verdict:** On Frappe alone, Documentation (72 across the trio) and
Question/Support (166) are **not viable**. Both are below the 100-issue
fallback threshold or the split threshold. The erpnext issue chooser
(`config.yml`) has `blank_issues_enabled: false`. It sends questions to the
forum and documentation fixes to docs.erpnext.com, so these classes are
structurally rare. The fallback was triggered for Documentation. Fallback
coverage is incomplete: vite has Documentation 281 but no strict Bug or
Question label, fastapi has Bug 114, and the other fallback counts were n/e.

## 4. Leakage & split specification

**Prediction-time inputs (`X`):** `title`, the initial `body` with template
boilerplate removed, `created_at`, author association, and fields the reporter
types into the template (for example `Module` and `Version`, parsed from the
body).

**Labels are training targets, never prediction-time input features.** Mapped
taxonomy labels only build `y`. No label (taxonomy, module, priority, status
or `duplicate`) may enter `X`.

Note: `bug_report.yaml` adds `bug` and `feature_request.md` adds
`feature-request` automatically at creation. Their headings ("Information
about bug", "Is your feature request related to a problem?") therefore act as
a proxy for the target. Strip template headings before vectorizing, or report
metrics with and without them.

**Prohibited as inputs:** `labels`, `comments`, `state`, `closed_at`,
`reactions`, `assignee`. The REST API only returns the *current* `assignee`,
which maintainers usually set during triage, after creation. Treat it as
unavailable at prediction time unless its creation-time value is captured
separately: `assigned` timeline events with a timestamp at or before
`created_at`.

**Data sufficiency first.** Rule: propose 70/15/15 only if every class has at
least 30 issues in each of val and test (at least 200 unique strict-mapped
issues).

| Scope | Bug | Feature | Documentation | Question/Support | 70/15/15 viable? |
| --- | --- | --- | --- | --- | --- |
| erpnext | 8,640 ✓ | 2,935 ✓ | 52 ✗ | 163 ✗ | 4-class **no**; Bug vs Feature **yes** |
| Frappe trio | 13,607 ✓ | 4,920 ✓ | 72 ✗ | 166 ✗ | 4-class **no**; Bug vs Feature **yes** |

The latest date per class is unknown (n/e). Documentation and Question may
cluster before the forum redirect, which would leave the chronological test
window almost empty. Verify this in Phase 1 before you commit to any split.

**Near-duplicate removal:** before splitting, compute TF-IDF cosine on title +
body. Pairs above a tuned threshold (start at 0.9) that cross a split boundary
are dropped from the later split.

**Repository-held-out test:** feasible for Bug and Feature (helpdesk: 362 /
206). Not feasible for Documentation or Question on Frappe.

## 5. Duplicate retrieval ground truth

`duplicate` labels exist in erpnext and helpdesk but not in frappe. Their
counts were n/e (budget). In the 6-issue sample: 0 duplicate labels, 0
"duplicate of #N" phrases, and 4 issues that mention `#N`.

Plan: positives are `duplicate`-labelled issues whose body or comments name a
`#N` target (comments are used only to build ground truth, never as model
input). Add a manually verified set of at least 100 positive pairs plus hard
negatives (same module, high TF-IDF similarity, confirmed not duplicate).
Report Precision@5, Recall@5 and MRR against the candidate pool available at
each query's `created_at`.

## 6. Priority & missing-info design inputs

- **Priority:** labels exist (`critical`, `High/Medium/Low Priority`) but their
  counts were n/e. Use explainable urgency scoring (rules plus features), not
  supervised priority, until counts show reliable coverage.
- **`bug_report.yaml`** fields:
  - `bug-info` "Information about bug": textarea, required
  - `module` "Module": dropdown, multiple, required
  - `exact-version` "Version" (Frappe + ERPNext): textarea, required
  - `install-method` "Installation method": dropdown, optional
  - `logs` "Relevant log output / Stack trace / Full Error Message.": textarea, optional
- **`feature_request.md`** prompts: duplicate-search checkbox,
  "Is your feature request related to a problem?", "Describe the solution
  you'd like", "Describe alternatives you've considered", "Impact" (one of 3
  checkboxes), "Additional context", "Environment" (ERPNext Version, Frappe
  Version, Deployment). Markdown templates enforce no required fields.
- **`config.yml`:** `blank_issues_enabled: false`. The contact link is
  "Community Forum".

## 7. Top 5 risks & owner decisions

1. **Taxonomy:** 4-class is not viable on Frappe. Choose between Bug vs
   Feature (2-class) on Frappe, or a multi-repo corpus that adds
   Documentation and Question.
2. **Incomplete audit:** per-label overlapping counts, priority and duplicate
   counts, latest dates per class, and most fallback counts are n/e. A fresh rerun (about 120 calls)
   with `--max-calls 125` covers the 88 skipped calls. At 30 search requests
   per minute this takes about 3 minutes.
3. **Template proxy leakage:** templates add the target label at creation.
   Without boilerplate stripping, metrics will be inflated.
4. **Sample bias:** the issues endpoint is 94% PRs on erpnext. Phase 1 must
   collect issues through Search (`is:issue`) or deeper pagination.
5. **Temporal drift:** 15 years of history and changes to templates and the
   forum redirect. Phase 1 needs a target dataset size and a start date (for
   example, issues since the issue-form adoption date).
