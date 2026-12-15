# Phase 0 dataset & repository feasibility audit

Every number here comes from `docs/audit_raw_summary.json`. That file was produced by
`python ml/data/audit_repos.py --max-calls 150` with an authenticated
`GITHUB_TOKEN`, generated 2026-12-14T20:35:56Z. Prompt:
`docs/prompts/phase-0-audit.md`. Counts come from GitHub Search (`is:issue`, so
PRs are excluded). They cover all time up to that snapshot, all states, and are
not filtered by date window. "n/e" means not executed.

## 1. API budget and check status

| Item | Value |
| --- | --- |
| Calls used | **150 / 150** (1 `/rate_limit` preflight, 149 audit calls). Stop reason: hard cap. |
| Preflight | core 4,846/5,000 remaining, search 30/30 remaining |
| Errors / retries | 0 non-200 responses, 0 rate-limit retries. Lowest Search `X-RateLimit-Remaining` was 12 (floor 10). |
| `incomplete_results: true` | none (every Search count is final) |
| Not executed (budget) | 5 priority-label counts: scikit-learn `Blocker`, `High Priority`, `Low Priority`; pandas `Blocker`, `Blocker for rc` |
| Not planned | helpdesk issue sample; per-class counts inside a start-date window; count for pandas `Usage Question` (not a strict label) |

Completed for all 7 repos: label inventory, total issue count, unique strict
class counts with earliest and latest date, overlapping per-label counts
(strict + duplicate labels), "duplicate of" phrase counts. Also completed:
priority-label counts for the Frappe trio, vite and fastapi; a 100-issue
`is:issue` sample for every repo except helpdesk; erpnext issue templates
(3 files fetched and parsed).

## 2. Unique issues per class after strict mapping (and date span)

Each issue is counted once. Issues whose labels map to more than one class are
excluded. Dates are earliest → latest `created_at` per class.

| Repo | Issues | Bug | Feature Request | Documentation | Question/Support |
| --- | --- | --- | --- | --- | --- |
| frappe/erpnext | 20,230 | 8,640 (2013-06 → 2026-12) | 2,935 (2013-06 → 2026-12) | 52 (2014-06 → 2026-01) | 163 (2014-09 → 2026-09) |
| frappe/frappe | 10,575 | 4,605 (2013-06 → 2026-12) | 1,779 (2013-12 → 2026-12) | 19 (2016-04 → 2025-12) | 0 (no label) |
| frappe/helpdesk | 1,352 | 362 (2022-02 → 2026-12) | 206 (2022-02 → 2026-10) | 1 (2022-09) | 3 (2022-03 → 2026-07) |
| scikit-learn/scikit-learn | 12,428 | 2,358 (2011-08 → 2026-12) | 1,934 (2010-10 → 2026-12) | 1,427 (2010-12 → 2026-12) | 115 (2015-07 → 2025-10) |
| pandas-dev/pandas | 28,790 | 9,328 (2010-09 → 2026-12) | 3,694 (2010-10 → 2026-11) | 2,543 (2011-08 → 2026-12) | 0 (no strict label) |
| vitejs/vite | 8,990 | 0 (no strict label) | 332 (2020-04 → 2025-12) | 281 (2020-08 → 2026-12) | 0 (no label) |
| fastapi/fastapi | 3,565 | 114 (2019-01 → 2026-09) | 114 (2019-01 → 2024-11) | 4 (2019-04 → 2024-10) | 3,092 (2019-01 → 2025-02) |

Overlapping per-label counts (one issue can carry several labels) are in
`repos.*.per_label_counts_overlapping`. Example for erpnext: `bug` 8,680,
`feature-request` 2,915, `Enhancement` 64, `documentation` 62, `question` 158,
`support` 44.

**Split rule:** 70/15/15 needs at least 30 issues per class in each of val and
test, which means at least **200** unique issues per class. Only scikit-learn
has 3 classes at or above 200 with clean labels in all 4 classes. No repo has
all 4 classes at 200 or more.

## 3. Strict `raw_label -> target_class` mapping (recommended repos)

| Repo | Bug | Feature Request | Documentation | Question/Support |
| --- | --- | --- | --- | --- |
| frappe/erpnext | `bug` | `Enhancement`, `feature-request` | `documentation` | `question`, `support` |
| frappe/frappe | `bug` | `feature-request` | `documentation` | — |
| frappe/helpdesk | `bug` | `enhancement`, `feature` | `documentation` | `question` |
| scikit-learn | `Bug` | `Enhancement`, `New Feature` | `Documentation` | `Question` |

These are full-match regexes (`strict_mapping_rules`). The following
taxonomy-like labels are excluded as ambiguous:

- erpnext: `needs-docs`, `frappe-support`, `unsupported version`, `debug-gha`
- frappe: `add-docs`, `docs-pending`, `docs-required`, `update-docs`, `no-docs`, `help-wanted`, `frappe-support`, `browser-support`, `Multi-DB Support`
- helpdesk: `bug-fix`
- scikit-learn: `upstream bug`, `help wanted`, `Needs Decision - Include Feature`, `module:feature_extraction`, `module:feature_selection`

All other labels (module, version, status, workflow, priority, duplicate) are
excluded from targets: 186 in erpnext, 144 in frappe, 41 in helpdesk and 107 in
scikit-learn (lists in the JSON).

## 4. Domain-shift / shortcut-learning assessment

Owner condition: fallback repos must provide clean labels across **all 4**
classes.

| Fallback | Strict labels for all 4 classes? | Verdict |
| --- | --- | --- |
| scikit-learn | Yes | **Only qualifying repo.** Question/Support is 115 (< 200). |
| pandas | No (Question is only `Usage Question`, outside the strict rules) | Adds Bug/Feature/Docs only, which raises the Docs skew. Not recommended. |
| vite | No (no `bug` or `question` label; bugs are tagged `p3-minor-bug` etc.) | Rejected |
| fastapi | Labels exist, but Docs is 4 and Question is 3,092 (92% of all Question issues across the 7 repos). Feature ends 2024-11, Question ends 2025-02 (`question-migrate` label). 83 of the 100 most recent issues have no label. | Rejected: Question would mean "fastapi" |

Recommended corpus (Frappe trio + scikit-learn), with the non-Frappe share per class:

| Class | Total | scikit-learn share |
| --- | --- | --- |
| Bug | 15,965 | 14.8% |
| Feature Request | 6,854 | 28.2% |
| Documentation | 1,499 | **95.2%** |
| Question/Support | 281 | 40.9% |

Bug, Feature and Question have issues from both domains. **Documentation is
almost entirely scikit-learn**, so repo identity is a likely shortcut for that
class. A per-repo cap cannot fix this: capping scikit-learn Docs at the Frappe
level (72) leaves 144, which is below 200.

**In-domain diagnostic:** score the Frappe Docs (72) and Question (166) issues
as a separate test slice. Also report per-repo slice metrics and a
repo-identity probe: a classifier that predicts the repo from `X`. With a
15% test share, the Frappe slice holds only about 10 Docs and 24 Question
issues, so report those slice metrics with confidence intervals.

## 5. Leakage & split specification

- **Labels are training targets, never prediction-time input features.**
- `X` = `title`, the initial `body` with template headings and boilerplate
  stripped, and safe creation-time metadata (for example `created_at`, plus
  reporter-typed `Module`/`Version` parsed from the body). Phase 2 keeps an
  ablation with and without stripping.
- Prohibited in `X`: `labels`, `comments`, `state`, `closed_at`, `reactions`,
  `assignee`. The REST API returns only the current assignee, which is usually
  set at triage. Treat it as unavailable unless an `assigned` timeline event
  at or before `created_at` captures it.
- **Template proxies:** erpnext `bug_report.yaml` auto-adds `bug`, and
  `feature_request.md` auto-adds `feature-request`. In the erpnext sample,
  88/100 bodies contain markdown headings: "Module" 51, "Information about bug"
  50, "Version" 50. Body-heading rates in the other samples: vite 94, pandas 84,
  fastapi 78, frappe 72, scikit-learn 72. Each repo's headings act as a proxy
  for both the class and the repo.
- **Title prefixes are target leakage:** 15/15 pandas sample titles start with
  `BUG:`/`DOC:`. Some erpnext titles start with "Feature Request:". Strip these
  prefixes along with the template headings.
- Remove near-duplicates (TF-IDF cosine) before the chronological split.

## 6. Duplicate & priority verdict

**Duplicate ground truth**

| Repo | `duplicate`-labelled issues | Issues matching "duplicate of" (title/body/comments) |
| --- | --- | --- |
| frappe/erpnext | 34 | 280 |
| frappe/frappe | 0 (no label) | 177 |
| frappe/helpdesk | 2 | 13 |
| scikit-learn | 0 (no label) | 483 |
| pandas (reference) | 1,136 `Duplicate Report` (the 41 `duplicated` issues in the raw summary are a DataFrame-method label, not duplicates; the classifier now excludes it) | 1,562 |
| vite (reference) | 341 | 657 |

The phrase counts are text matches from Search, not verified links. In the
100-issue samples, the body regex `duplicate of #N` matched 0 times (comments
were not fetched). Verdict: Precision@5 / Recall@5 / MRR are **feasible** if
they combine mined links with the planned ~100 curated pairs. The mined links
would be 36 labelled Frappe duplicates plus up to 953 phrase candidates in the
recommended corpus. Phase 1 must fetch comments for those candidates (1 core
call each) to extract and verify the `#N` target. Comments are used only for
ground truth.

**Priority labels** (overlapping counts):
- erpnext: `critical` 87, `High` 65, `Medium` 220, `Low` 175 (at most 547 of 20,230 issues, ≤2.7%)
- frappe: 57 of 10,575 (≤0.5%)
- helpdesk: 51 of 1,352 (≤3.8%)

These labels are sparse and added during triage. **Urgency stays explainable
and rules-based**, not supervised.

## 7. Sample quality (100 most recent `is:issue` via Search)

| Repo | Empty / <50-char bodies | No labels | Strict class in sample | Notes |
| --- | --- | --- | --- | --- |
| erpnext (2026-11-29 → 12-14) | 0 / 0 | 0 | Bug 80, Feature 15, 5 conflicts | 37 `accounts`, 24 `selling`: module labels are present but never the only labels |
| frappe | 0 / 0 | 56 | Bug 32, Feature 12 | Majority unlabelled |
| scikit-learn | 0 / 0 | 6 | Bug 40, Feature 6, Docs 4 | 43 still `Needs Triage` |
| pandas | 0 / 0 | 1 | Bug 58, Docs 20 | |
| vite | 0 / 0 | 25 | Docs 2 | Bugs carry `p*` priority labels instead of `bug` |
| fastapi | 2 / 12 | 83 | Bug 16 | Mostly unlabelled since the move to Discussions |

Up to 15 example titles and labels per repo are in `repos.*.sample.examples`.
erpnext `config.yml` has `blank_issues_enabled: false` and a "Community Forum"
contact link. This explains why Docs and Question are structurally rare on Frappe.

## 8. Final freeze recommendation

**Conditional-Go** on a 4-class corpus of **frappe/erpnext (primary demo),
frappe/frappe, frappe/helpdesk and scikit-learn/scikit-learn**, with the
strict mapping in §3. pandas, vite and fastapi are excluded (§4).

- **Target sample size per class:** cap each repo × class at 1,000 issues
  (before dedup).
  - Bug ≈ 3,362 (1,000 + 1,000 + 362 + 1,000)
  - Feature ≈ 3,206
  - Documentation ≈ 1,072 (93% scikit-learn)
  - Question/Support = all 281
  - GitHub Search returns at most 1,000 results per query, so collection must
    slice queries by creation date.
- **Start-date window:** 2015-07-01 → 2026-12-14 snapshot. 2015-07 is the first
  month in which every class has issues in this corpus (scikit-learn Question
  starts 2015-07-24). In-window counts were **not measured**: recount them
  first in Phase 1, then apply the 200-per-class rule before fixing the 70/15/15
  cutoffs.
- **Blocker for owner sign-off:** Documentation is 95% scikit-learn, so the
  Docs class risks learning the repository instead of the intent. Option 1:
  accept it with the §4 diagnostics (Frappe in-domain slice, repo-identity
  probe, per-repo metrics). Option 2: drop or merge Documentation.
