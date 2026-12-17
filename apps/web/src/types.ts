export type Category = "Bug" | "Feature Request" | "Documentation" | "Question/Support";
export const CATEGORIES: Category[] = ["Bug", "Feature Request", "Documentation", "Question/Support"];

export interface TopTerm {
  term: string;
  weight: number;
}

export interface Classification {
  category: Category | null;
  candidate_category: Category;
  confidence: number;
  threshold: number;
  probabilities: Record<string, number>;
  review_status: "auto_triaged" | "needs_human_review";
  review_reasons: string[];
  warnings: string[];
  explanation: { method: string; top_terms: TopTerm[]; summary: string };
}

export interface UrgencySignal {
  rule: string;
  points: number;
  evidence: string;
}

export interface Urgency {
  method: string;
  score: number;
  level: "low" | "medium" | "high" | "critical";
  signals: UrgencySignal[];
  note: string;
}

export interface MissingItem {
  field: string;
  severity: string;
  message: string;
}

export interface CompletenessCheck {
  field: string;
  severity: string | null;
  status: "present" | "missing" | "not_applicable";
}

export interface MissingInformation {
  method: string;
  category_checked: Category;
  complete: boolean;
  missing: MissingItem[];
  checks?: CompletenessCheck[];
}

export interface DuplicateCandidate {
  repo: string;
  number: number;
  url: string;
  created_at: string;
  similarity: number;
}

export interface Duplicates {
  status: string;
  candidates: DuplicateCandidate[];
  note: string;
}

export interface TriageResponse {
  model_version: string;
  repo: string;
  classification: Classification;
  urgency: Urgency;
  missing_information: MissingInformation;
  duplicates: Duplicates;
}

export interface TriageInput {
  title: string;
  body: string;
  repo: string;
  issue_number?: number;
}

export interface GithubIssue {
  repo: string;
  number: number;
  title: string;
  body: string;
  body_truncated?: boolean;
  html_url: string;
  state?: string | null;
  created_at?: string | null;
  phase1_split?: string | null;
}

export interface QueueItem {
  issue: GithubIssue;
  triage: TriageResponse | null;
}

export interface DemoIssuesResponse {
  snapshot: {
    version: string;
    repo: string;
    fetched_at: string;
    source: string;
    total_open_at_fetch: number | null;
    note: string;
  };
  total: number;
  offset: number;
  limit: number;
  items: QueueItem[];
}

export interface RepoIssuesResponse {
  repo: string;
  total_open: number | null;
  incomplete_results: boolean;
  items: QueueItem[];
}

export interface Health {
  status: string;
  service: string;
  version: string;
}

export interface ModelSummary {
  id: string;
  name: string;
  n: number;
  macro_f1: number;
  macro_f1_95ci?: [number, number];
  accuracy: number;
  accuracy_95ci?: [number, number];
  calibration?: { ece_top1: number; brier_multiclass: number; log_loss: number };
}

export interface PerClassMetrics {
  precision: number;
  recall: number;
  f1: number;
  support: number;
}

export interface AbstentionSplit {
  threshold: number;
  coverage: number;
  selective_accuracy: number;
  selective_macro_f1: number;
}

export interface ModelMetrics {
  model: {
    version: string;
    type: string;
    classes: string[];
    artifact: { path: string; sha256: string; bytes: number };
    training_data: { dataset_sha256: string; manifest_sha256: string; split_sizes: Record<string, number> };
    inputs: string;
  };
  split_sizes: Record<string, number>;
  comparison: ModelSummary[];
  selected_model: string;
  test: {
    per_class: Record<string, PerClassMetrics>;
    confusion_matrix: { labels: string[]; rows_true_cols_pred: number[][] };
  };
  per_repo: Record<string, { n: number; accuracy: number; accuracy_95ci_wilson: [number, number]; present_classes: string[] }>;
  abstention: { rule: string; val: AbstentionSplit; test: AbstentionSplit };
  transfer: {
    frappe_documentation: { n: number; recall_Documentation: number; recall_95ci_wilson: [number, number]; abstained_at_t: number };
    frappe_question_support_ablation: { n: number; "recall_Question/Support": number; recall_95ci_wilson: [number, number] };
  };
  shortcut: { repo_predictability_from_text: { four_repo_accuracy: number; frappe_vs_scikit_learn_accuracy: number } };
  duplicates: {
    version: string;
    candidates: { total: number; manually_verified: number; both_ends_in_index: number };
    metrics: Record<string, number> | null;
    status: string;
  };
  known_limitations: Record<string, string>;
  sources: { path: string; sha256: string }[];
}

// ---- automation, approvals, audit ------------------------------------------------

export type PriorityLevel = "critical" | "high" | "medium" | "low";

export interface PriorityComponent {
  rule: string;
  points: number;
  match: string;
  component?: string;
}

export interface PriorityRecommendation {
  method: string;
  is_ml_model: boolean;
  weights: Record<string, number>;
  scale: string;
  score: number;
  recommended_priority: PriorityLevel;
  components: Record<string, number>;
  contributions: Record<string, number>;
  category_used: string;
  evidence: PriorityComponent[];
  explanation: string;
  note: string;
}

export interface ClarificationQuestion {
  field: string;
  question: string;
  severity: string;
}

export interface Capabilities {
  webhook_signature_verification: boolean;
  github_app_authentication: boolean;
  github_oauth_login: boolean;
  allowlist_login: boolean;
  llm_assistance: boolean;
  session_secret_configured: boolean;
  persistent_database: boolean;
  read_only_pat: boolean;
  dry_run_executor: boolean;
}

export interface AuthMe {
  authenticated: boolean;
  login?: string;
  name?: string | null;
  avatar_url?: string | null;
  via?: string;
  csrf_token?: string;
  session_token?: string;
  expires_at?: string;
  allowed_repositories?: string[] | "*";
  reason?: string;
  capabilities: Capabilities;
  oauth_configured?: boolean;
  dev_login_enabled?: boolean;
}

export type ProposalState = "PENDING" | "APPROVED" | "REJECTED" | "EXECUTING" | "EXECUTED" | "FAILED" | "PARTIALLY_EXECUTED" | "EXPIRED" | "REVOKED";

export interface ActionExecution {
  id: number;
  status: string;
  attempt: number;
  response_status: number | null;
  response_body: Record<string, unknown> | null;
  error: string | null;
  github_object_url: string | null;
  executed_by: string;
  created_at: string | null;
  completed_at: string | null;
}

export interface ProposedAction {
  id: number;
  kind: "add_label" | "post_comment";
  payload: { label?: string; body?: string; purpose?: string };
  rationale: string;
  approved: boolean;
  status: string;
  execution: ActionExecution | null;
}

export interface ProposalPrediction {
  model_version: string;
  category: string | null;
  candidate_category: string;
  confidence: number;
  threshold: number;
  review_status: string;
  review_reasons: string[];
  priority_score: number | null;
  priority_level: string | null;
  urgency_score: number | null;
  duplicate_candidates: DuplicateCandidate[];
  completeness_complete: boolean;
}

export interface ProposalIssue {
  id: number;
  repository: string;
  number: number;
  title: string;
  html_url: string;
  state: string;
  labels: string[];
  author_login: string | null;
  content_fingerprint: string;
  github_updated_at: string | null;
}

export interface ApprovalDetail {
  id: number;
  state: ProposalState;
  issue: ProposalIssue;
  prediction: ProposalPrediction;
  reviewed_snapshot: Record<string, unknown>;
  actions: ProposedAction[];
  expires_at: string;
  decided_by: string | null;
  decided_at: string | null;
  decision_note: string | null;
  created_at: string;
  updated_at: string;
  execution_started_at: string | null;
  execution_finished_at: string | null;
  history?: AuditEventItem[];
  executable?: boolean;
  execution?: {
    proposal_state: string;
    executed: { action_id: number; kind: string; payload: Record<string, unknown>; object_url?: string | null }[];
    failed: { action_id: number; kind: string; error: string; status: number }[];
    skipped: { action_id?: number; reason: string; execution_id?: number }[];
    error: string | null;
  };
}

export interface ApprovalsResponse {
  total: number;
  limit: number;
  offset: number;
  counts: Record<string, number>;
  viewer: string;
  items: ApprovalDetail[];
}

export interface AuditEventItem {
  id: number;
  at: string | null;
  event_type: string;
  actor: string | null;
  actor_type: string;
  repository: string | null;
  issue_number: number | null;
  proposal_id: number | null;
  delivery_id: string | null;
  summary: string;
  detail: Record<string, unknown>;
}

export interface ActivityResponse {
  total: number;
  limit: number;
  offset: number;
  event_types: Record<string, number>;
  items: AuditEventItem[];
}

export interface DashboardSummary {
  totals: {
    repositories: number;
    issues: number;
    issues_analysed: number;
    triage_runs: number;
    proposals: number;
    pending_approvals: number;
    awaiting_execution: number;
    successful_actions: number;
    failed_actions: number;
    skipped_actions: number;
    needs_human_review: number;
    critical_or_high_priority: number;
    incomplete_issues: number;
    issues_with_duplicate_hint: number;
  };
  proposal_states: Record<string, number>;
  category_distribution: Record<string, number>;
  priority_distribution: Record<string, number>;
  model_versions: Record<string, number>;
  recent_activity: AuditEventItem[];
  viewer?: string;
}

export interface QueueItemView {
  issue: {
    id: number;
    repository: string;
    number: number;
    title: string;
    html_url: string;
    state: string;
    labels: string[];
    author_login: string | null;
    github_updated_at: string | null;
    content_fingerprint: string;
  };
  triage: {
    run_id: number;
    created_at: string | null;
    model_version: string;
    category: string | null;
    candidate_category: string;
    confidence: number;
    threshold: number;
    review_status: string;
    review_reasons: string[];
    warnings: string[];
    priority_score: number | null;
    priority_level: PriorityLevel | null;
    priority_explanation: string | null;
    urgency_score: number | null;
    complete: boolean;
    missing_required: string[];
    clarification_questions: ClarificationQuestion[];
    duplicate_count: number;
    top_duplicate: DuplicateCandidate | null;
    duplicate_threshold_hint: number;
    analysis: Record<string, unknown>;
    explanation_summary: string | null;
  };
  approval: {
    proposal_id: number | null;
    state: ProposalState | null;
    action_count: number;
    approved_count: number;
    expires_at: string | null;
  };
}

export interface QueueResponse {
  total: number;
  limit: number;
  offset: number;
  items: QueueItemView[];
  viewer?: string;
}

export interface WebhookDeliveriesResponse {
  items: {
    id: number;
    delivery_id: string;
    event: string;
    action: string | null;
    repository: string | null;
    issue_number: number | null;
    status: string;
    outcome_detail: string | null;
    signature_verified: boolean;
    received_at: string | null;
    processed_at: string | null;
    sender_login: string | null;
  }[];
}

export interface FeedbackInput {
  field: string;
  corrected?: string | null;
  predicted?: string | null;
  note?: string | null;
}

// The automation engine adds these keys to the triage payload without changing the old ones.
export interface EnrichedTriageResponse extends TriageResponse {
  priority?: PriorityRecommendation;
  llm?: { enabled: boolean; used: boolean; summary: string | null; clarification_message: string | null; error?: string | null };
}
