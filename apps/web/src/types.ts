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
