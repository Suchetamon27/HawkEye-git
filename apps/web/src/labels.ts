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
