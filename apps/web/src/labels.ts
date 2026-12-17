const FIELD_LABELS: Record<string, string> = {
  description: "Description",
  steps_to_reproduce: "Steps to reproduce",
  expected_vs_actual: "Expected vs actual behaviour",
  version: "Version",
  error_output_or_screenshot: "Error output or screenshot",
  problem_or_use_case: "Problem or use case",
  documentation_location: "Documentation location",
  unanswered_template_sections: "Unanswered template sections",
};

const RULE_LABELS: Record<string, string> = {
  security: "Security",
  data_loss: "Data loss",
  financial_integrity: "Financial integrity",
  outage_or_crash: "Outage or crash",
  blocking: "Blocking",
  regression: "Regression",
  production_impact: "Production impact",
  error_evidence: "Error evidence",
};

const REASON_LABELS: Record<string, string> = {
  question_support_abstention: "Question/Support abstention: this class is never auto-assigned",
  low_confidence: "Confidence is below the validation-derived threshold",
};

const WARNING_LABELS: Record<string, string> = {
  documentation_domain_shift: "Documentation domain-shift warning: Documentation was learned mostly from scikit-learn issues, so this label is unreliable for other repositories.",
  repository_not_in_training_corpus: "This repository was not in the training corpus; accuracy here is unknown.",
};

const humanize = (s: string) => s.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());

export const fieldLabel = (f: string) => FIELD_LABELS[f] ?? humanize(f);
export const ruleLabel = (r: string) => RULE_LABELS[r] ?? humanize(r);
export const reasonLabel = (r: string) => REASON_LABELS[r] ?? humanize(r);
export const warningLabel = (w: string) => WARNING_LABELS[w] ?? humanize(w);

const EVENT_LABELS: Record<string, string> = {
  "webhook.ignored": "Webhook ignored",
  "webhook.duplicate_ignored": "Duplicate delivery skipped",
  "webhook.signature_rejected": "Signature rejected",
  "webhook.invalid_payload": "Invalid payload",
  "webhook.installation_rejected": "Installation rejected",
  "webhook.private_repository_ignored": "Private repository ignored",
  "issue.received": "Issue received",
  "triage.completed": "Triage completed",
  "triage.failed": "Triage failed",
  "proposal.created": "Proposal created",
  "proposal.action_edited": "Action edited",
  "proposal.action_removed": "Action removed",
  "approval.approved": "Approved",
  "approval.rejected": "Rejected",
  "approval.revoked": "Approval revoked",
  "approval.expired": "Approval expired",
  "approval.executing": "Executing",
  "approval.executed": "Executed",
  "approval.failed": "Execution failed",
  "approval.partially_executed": "Partially executed",
  "approval.request_received": "Approval recorded",
  "approval.execute_requested": "Execution requested",
  "execution.preflight_failed": "Pre-flight check failed",
  "github.executed": "GitHub action applied",
  "github.execution_skipped": "GitHub action skipped",
  "github.execution_failed": "GitHub action failed",
  "maintainer.feedback": "Maintainer feedback",
  "auth.logout": "Signed out",
};

const STATE_TONES: Record<string, "accent" | "amber" | "red" | "neutral" | "sky"> = {
  PENDING: "amber",
  APPROVED: "sky",
  REJECTED: "red",
  EXECUTING: "sky",
  EXECUTED: "accent",
  FAILED: "red",
  PARTIALLY_EXECUTED: "amber",
  EXPIRED: "neutral",
  REVOKED: "neutral",
};

export const eventLabel = (t: string) => EVENT_LABELS[t] ?? humanize(t.replace(/\./g, " "));
export const stateTone = (s: string | null | undefined) => (s ? (STATE_TONES[s] ?? "neutral") : "neutral");
export const stateLabel = (s: string | null | undefined) => (s ? s.replace(/_/g, " ") : "no proposal");
export const actionKindLabel = (kind: string) => (kind === "add_label" ? "Add label" : kind === "post_comment" ? "Post comment" : humanize(kind));
export const purposeLabel = (p: string | undefined) =>
  p === "triage_summary" ? "Triage summary comment" : p === "request_more_info" ? "Request missing information" : p === "category" ? "Category label" : p === "priority" ? "Priority label" : humanize(p ?? "action");
