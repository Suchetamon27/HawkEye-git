import { fieldLabel } from "./labels";
import type { TriageResponse } from "./types";

/** Display-only cut-off for suggesting a duplicate check. Not validated: retrieval quality is unmeasured. */
export const DUPLICATE_HINT_SIMILARITY = 0.5;

export type NextActionKind = "request_info" | "human_review" | "inspect_duplicate" | "verify_label" | "ready";

export function nextAction(r: TriageResponse): { kind: NextActionKind; text: string } {
  const required = r.missing_information.missing.filter((m) => m.severity === "required");
  if (required.length) {
    return { kind: "request_info", text: `Ask the reporter for: ${required.map((m) => fieldLabel(m.field).toLowerCase()).join(", ")}.` };
  }
  if (r.classification.review_status === "needs_human_review") {
    return { kind: "human_review", text: `Route to a maintainer for classification; the model's top candidate (${r.classification.candidate_category}) was withheld.` };
  }
  const top = r.duplicates.candidates[0];
  if (top && top.similarity >= DUPLICATE_HINT_SIMILARITY) {
    return { kind: "inspect_duplicate", text: `Compare with #${top.number} before triaging; it is textually similar (unverified).` };
  }
  if (r.classification.warnings.includes("documentation_domain_shift")) {
    return { kind: "verify_label", text: `Verify the ${r.classification.category} label manually (cross-repository domain-shift warning) before triaging.` };
  }
  return { kind: "ready", text: `Ready for maintainer triage as ${r.classification.category} with ${r.urgency.level} rules-based urgency.` };
}
