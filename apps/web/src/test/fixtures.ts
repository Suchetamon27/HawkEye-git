// Test doubles for API responses. Shapes mirror services/api; values are arbitrary test inputs, not model outputs.
import type { DemoIssuesResponse, ModelMetrics, TriageResponse } from "../types";

const checksFor = (present: string[], missing: string[], na: string[]) => [
  ...present.map((field) => ({ field, severity: "required", status: "present" as const })),
  ...missing.map((field) => ({ field, severity: "required", status: "missing" as const })),
  ...na.map((field) => ({ field, severity: null, status: "not_applicable" as const })),
];

export const bugResult: TriageResponse = {
  model_version: "triage-v1",
  repo: "frappe/erpnext",
  classification: {
    category: "Bug",
    candidate_category: "Bug",
    confidence: 0.9169,
    threshold: 0.6,
    probabilities: { Bug: 0.9169, "Feature Request": 0.05, Documentation: 0.0131, "Question/Support": 0.02 },
    review_status: "auto_triaged",
    review_reasons: [],
    warnings: [],
    explanation: {
      method: "linear_term_contributions",
      top_terms: [
        { term: "frappe", weight: 0.31 },
        { term: "v15", weight: 0.2 },
        { term: "after", weight: 0.11 },
        { term: "erpnext", weight: 0.1 },
        { term: "fails", weight: 0.09 },
      ],
      summary: "Model's top class is Bug with confidence 0.9169 (threshold 0.60).",
    },
  },
  urgency: {
    method: "rules_v1",
    score: 25,
    level: "medium",
    signals: [
      { rule: "regression", points: 15, evidence: "after upgrading" },
      { rule: "error_evidence", points: 10, evidence: "Traceback (most recent call last)" },
    ],
    note: "Heuristic keyword rules. Not validated.",
  },
  missing_information: {
    method: "rules_v1",
    category_checked: "Bug",
    complete: true,
    missing: [],
    checks: checksFor(["description", "steps_to_reproduce"], [], ["problem_or_use_case", "documentation_location"]),
  },
  duplicates: {
    status: "prototype_not_evaluated",
    candidates: [{ repo: "frappe/erpnext", number: 42209, url: "https://github.com/frappe/erpnext/issues/42209", created_at: "2024-07-01T00:00:00Z", similarity: 0.2037 }],
    note: "Prototype: retrieval quality is unmeasured.",
  },
};

export const questionResult: TriageResponse = {
  ...bugResult,
  classification: {
    ...bugResult.classification,
    category: null,
    candidate_category: "Question/Support",
    confidence: 0.6012,
    probabilities: { Bug: 0.15, "Feature Request": 0.25, Documentation: 0.0, "Question/Support": 0.6012 },
    review_status: "needs_human_review",
    review_reasons: ["question_support_abstention"],
    explanation: { ...bugResult.classification.explanation, summary: "Question/Support is not assigned automatically (Frappe transfer 0/141)." },
  },
  urgency: { ...bugResult.urgency, score: 0, level: "low", signals: [] },
  missing_information: {
    method: "rules_v1",
    category_checked: "Question/Support",
    complete: true,
    missing: [{ field: "version", severity: "recommended", message: "State the version of the software you are using." }],
    checks: [
      { field: "description", severity: "required", status: "present" },
      { field: "version", severity: "recommended", status: "missing" },
      { field: "steps_to_reproduce", severity: null, status: "not_applicable" },
    ],
  },
  duplicates: { status: "prototype_not_evaluated", candidates: [], note: "Prototype." },
};

export const docResult: TriageResponse = {
  ...bugResult,
  repo: "frappe/frappe",
  classification: { ...bugResult.classification, category: "Documentation", candidate_category: "Documentation", warnings: ["documentation_domain_shift"] },
};

export const incompleteResult: TriageResponse = {
  ...bugResult,
  missing_information: {
    method: "rules_v1",
    category_checked: "Bug",
    complete: false,
    missing: [
      { field: "steps_to_reproduce", severity: "required", message: "Add the steps that reproduce the problem." },
      { field: "unanswered_template_sections", severity: "recommended", message: "Template sections left as '_No response_': Version." },
    ],
    checks: checksFor(["description"], ["steps_to_reproduce"], ["documentation_location"]),
  },
  duplicates: { status: "index_unavailable", candidates: [], note: "Index not built." },
};

export const demoResponse: DemoIssuesResponse = {
  snapshot: { version: "erpnext-open-v1", repo: "frappe/erpnext", fetched_at: "2026-12-15T11:11:45Z", source: "search", total_open_at_fetch: 1475, note: "" },
  total: 2,
  offset: 0,
  limit: 30,
  items: [
    { issue: { repo: "frappe/erpnext", number: 101, title: "Stock ledger crash", body: "b", html_url: "https://github.com/frappe/erpnext/issues/101", phase1_split: "test" }, triage: bugResult },
    { issue: { repo: "frappe/erpnext", number: 102, title: "How to print?", body: "b", html_url: "https://github.com/frappe/erpnext/issues/102", phase1_split: null }, triage: questionResult },
  ],
};

export const metricsResponse: ModelMetrics = {
  model: {
    version: "triage-v1",
    type: "CalibratedClassifierCV(LinearSVC)",
    classes: ["Bug", "Documentation", "Feature Request", "Question/Support"],
    artifact: { path: "artifacts/triage_model_v1.joblib", sha256: "aaa111", bytes: 1 },
    training_data: { dataset_sha256: "bbb222", manifest_sha256: "ccc333", split_sizes: { train: 10, val: 2, test: 2 } },
    inputs: "title + body",
  },
  split_sizes: { train: 10, val: 2, test: 2 },
  comparison: [
    { id: "logistic_regression", name: "Logistic Regression", n: 2, macro_f1: 0.111, accuracy: 0.5 },
    { id: "calibrated_linear_svc", name: "Calibrated LinearSVC", n: 2, macro_f1: 0.222, macro_f1_95ci: [0.1, 0.3], accuracy: 0.5, calibration: { ece_top1: 0.05, brier_multiclass: 0.2, log_loss: 0.5 } },
  ],
  selected_model: "calibrated_linear_svc",
  test: {
    per_class: { Bug: { precision: 0.7, recall: 0.9, f1: 0.8, support: 5 }, "Question/Support": { precision: 0, recall: 0, f1: 0, support: 3 } },
    confusion_matrix: { labels: ["Bug", "Question/Support"], rows_true_cols_pred: [[7, 1], [3, 0]] },
  },
  per_repo: { "frappe/erpnext": { n: 4, accuracy: 0.75, accuracy_95ci_wilson: [0.3, 0.95], present_classes: ["Bug"] } },
  abstention: { rule: "abstain below t", val: { threshold: 0.6, coverage: 0.9, selective_accuracy: 0.9, selective_macro_f1: 0.7 }, test: { threshold: 0.6, coverage: 0.8, selective_accuracy: 0.85, selective_macro_f1: 0.6 } },
  transfer: {
    frappe_documentation: { n: 57, recall_Documentation: 0.1404, recall_95ci_wilson: [0.0729, 0.2532], abstained_at_t: 15 },
    frappe_question_support_ablation: { n: 141, "recall_Question/Support": 0, recall_95ci_wilson: [0, 0.0265] },
  },
  shortcut: { repo_predictability_from_text: { four_repo_accuracy: 0.8745, frappe_vs_scikit_learn_accuracy: 0.99 } },
  duplicates: { version: "dup", candidates: { total: 14, manually_verified: 0, both_ends_in_index: 0 }, metrics: null, status: "Prototype." },
  known_limitations: { documentation: "doc limit", question_support: "qs limit", generalisation: "gen limit", explanations: "x" },
  sources: [{ path: "docs/phase1/baseline_metrics.json", sha256: "ddd444" }],
};

type Handler = (init?: RequestInit) => unknown | Promise<unknown>;

export const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

/** Routes fetch calls by path prefix (after the API base URL). Handlers return a Response or a JSON body. */
export function routeFetch(routes: Record<string, Handler>) {
  return async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input));
    const path = url.pathname;
    const key = Object.keys(routes).find((k) => path === k);
    if (!key) throw new TypeError(`unrouted ${path}`);
    const out = await routes[key](init);
    return out instanceof Response ? out : json(out);
  };
}

// ---- automation fixtures (shapes mirror services/api; values are test doubles) ----
import type { ActivityResponse, ApprovalDetail, AuthMe, DashboardSummary, QueueResponse } from "../types";

export const authMe: AuthMe = {
  authenticated: true,
  login: "maintainer",
  name: "Maintainer",
  via: "dev",
  csrf_token: "csrf-test-token",
  session_token: "signed.session.token",
  allowed_repositories: "*",
  capabilities: {
    webhook_signature_verification: true,
    github_app_authentication: true,
    github_oauth_login: false,
    allowlist_login: true,
    llm_assistance: false,
    session_secret_configured: true,
    persistent_database: true,
    read_only_pat: false,
    dry_run_executor: false,
  },
};

export const authAnonymous: AuthMe = {
  authenticated: false,
  reason: "no_session",
  oauth_configured: false,
  dev_login_enabled: true,
  capabilities: authMe.capabilities,
};

export const approvalPending: ApprovalDetail = {
  id: 7,
  state: "PENDING",
  issue: {
    id: 3,
    repository: "frappe/erpnext",
    number: 42,
    title: "Sales Invoice submit fails with ValidationError",
    html_url: "https://github.com/frappe/erpnext/issues/42",
    state: "open",
    labels: [],
    author_login: "reporter",
    content_fingerprint: "fp-1",
    github_updated_at: "2026-12-18T10:00:00Z",
  },
  prediction: {
    model_version: "triage-v1",
    category: "Bug",
    candidate_category: "Bug",
    confidence: 0.9101,
    threshold: 0.6,
    review_status: "auto_triaged",
    review_reasons: [],
    priority_score: 24.2,
    priority_level: "low",
    urgency_score: 10,
    duplicate_candidates: [{ repo: "frappe/erpnext", number: 42209, url: "https://github.com/frappe/erpnext/issues/42209", created_at: "2024-07-01T00:00:00Z", similarity: 0.2704 }],
    completeness_complete: true,
  },
  reviewed_snapshot: { content_fingerprint: "fp-1" },
  actions: [
    { id: 11, kind: "add_label", payload: { label: "bug", purpose: "category" }, rationale: "Model classified the issue as Bug with confidence 0.9101.", approved: false, status: "proposed", execution: null },
    { id: 12, kind: "post_comment", payload: { body: "### HawkEye triage summary", purpose: "triage_summary" }, rationale: "Advisory triage summary.", approved: false, status: "proposed", execution: null },
  ],
  expires_at: "2026-12-18T11:00:00Z",
  decided_by: null,
  decided_at: null,
  decision_note: null,
  created_at: "2026-12-18T10:00:00Z",
  updated_at: "2026-12-18T10:00:00Z",
  execution_started_at: null,
  execution_finished_at: null,
  history: [{ id: 1, at: "2026-12-18T10:00:00Z", event_type: "proposal.created", actor: "system", actor_type: "system", repository: "frappe/erpnext", issue_number: 42, proposal_id: 7, delivery_id: "d-1", summary: "Proposed 2 actions", detail: {} }],
};

export const approvalApproved: ApprovalDetail = {
  ...approvalPending,
  state: "APPROVED",
  decided_by: "maintainer",
  decided_at: "2026-12-18T10:05:00Z",
  decision_note: "category label is correct",
  actions: approvalPending.actions.map((a) => ({ ...a, approved: a.id === 11, status: a.id === 11 ? "approved" : "proposed" })),
};

export const approvalExecuted: ApprovalDetail = {
  ...approvalApproved,
  state: "EXECUTED",
  actions: approvalApproved.actions.map((a) =>
    a.id === 11
      ? { ...a, status: "executed", execution: { id: 4, status: "executed", attempt: 1, response_status: 200, response_body: { name: "bug" }, error: null, github_object_url: "https://github.com/frappe/erpnext/issues/42", executed_by: "maintainer", created_at: "2026-12-18T10:06:00Z", completed_at: "2026-12-18T10:06:01Z" } }
      : a,
  ),
};

export const approvalsResponse = { total: 1, limit: 50, offset: 0, counts: { PENDING: 1 }, viewer: "maintainer", items: [approvalPending] };

export const dashboardSummary: DashboardSummary = {
  totals: {
    repositories: 1,
    issues: 3,
    issues_analysed: 3,
    triage_runs: 4,
    proposals: 3,
    pending_approvals: 2,
    awaiting_execution: 1,
    successful_actions: 5,
    failed_actions: 1,
    skipped_actions: 0,
    needs_human_review: 1,
    critical_or_high_priority: 2,
    incomplete_issues: 1,
    issues_with_duplicate_hint: 2,
  },
  proposal_states: { PENDING: 2, EXECUTED: 1 },
  category_distribution: { Bug: 2, "Feature Request": 0, Documentation: 0, "Question/Support": 0, withheld: 1 },
  priority_distribution: { critical: 1, high: 1, medium: 1, low: 0, unknown: 0 },
  model_versions: { "triage-v1": 4 },
  recent_activity: [{ id: 9, at: "2026-12-18T10:06:00Z", event_type: "github.executed", actor: "maintainer", actor_type: "maintainer", repository: "frappe/erpnext", issue_number: 42, proposal_id: 7, delivery_id: null, summary: "Approved add_label on frappe/erpnext#42: executed (bug)", detail: {} }],
  viewer: "maintainer",
};

export const queueItem = (over: Partial<QueueResponse["items"][number]["triage"]> = {}, issue: Partial<QueueResponse["items"][number]["issue"]> = {}) => ({
  issue: { id: 1, repository: "frappe/erpnext", number: 101, title: "Stock ledger crash", html_url: "https://github.com/frappe/erpnext/issues/101", state: "open", labels: [], author_login: "reporter", github_updated_at: null, content_fingerprint: "fp", ...issue },
  triage: {
    run_id: 1,
    created_at: "2026-12-18T10:00:00Z",
    model_version: "triage-v1",
    category: "Bug" as string | null,
    candidate_category: "Bug",
    confidence: 0.9,
    threshold: 0.6,
    review_status: "auto_triaged",
    review_reasons: [] as string[],
    warnings: [] as string[],
    priority_score: 61,
    priority_level: "high" as const,
    priority_explanation: "Priority score 61.0/100 -> recommended 'high'.",
    urgency_score: 25,
    complete: true,
    missing_required: [] as string[],
    clarification_questions: [] as { field: string; question: string; severity: string }[],
    duplicate_count: 1,
    top_duplicate: { repo: "frappe/erpnext", number: 42209, url: "https://github.com/frappe/erpnext/issues/42209", created_at: "2024-07-01T00:00:00Z", similarity: 0.3 },
    duplicate_threshold_hint: 0.5,
    analysis: {
      classification: { explanation: { top_terms: [{ term: "frappe", weight: 0.31 }], summary: "Model's top class is Bug." } },
      priority: { evidence: [{ component: "severity", rule: "outage_or_crash", match: "crash", points: 0.3 }] },
      duplicates: { candidates: [{ repo: "frappe/erpnext", number: 42209, url: "https://github.com/frappe/erpnext/issues/42209", similarity: 0.3 }] },
    },
    explanation_summary: "Model's top class is Bug.",
    ...over,
  },
  approval: { proposal_id: 7, state: "PENDING" as const, action_count: 2, approved_count: 0, expires_at: "2026-12-18T11:00:00Z", ...{} },
});

export const activityResponse: ActivityResponse = {
  total: 2,
  limit: 100,
  offset: 0,
  event_types: { "github.executed": 1, "proposal.created": 1 },
  items: [
    { id: 9, at: "2026-12-18T10:06:00Z", event_type: "github.executed", actor: "maintainer", actor_type: "maintainer", repository: "frappe/erpnext", issue_number: 42, proposal_id: 7, delivery_id: null, summary: "Approved add_label on frappe/erpnext#42: executed (bug)", detail: { payload: { label: "bug" } } },
    { id: 8, at: "2026-12-18T10:00:00Z", event_type: "proposal.created", actor: "system", actor_type: "system", repository: "frappe/erpnext", issue_number: 42, proposal_id: 7, delivery_id: "d-1", summary: "Proposed 2 actions for frappe/erpnext#42", detail: {} },
  ],
};
