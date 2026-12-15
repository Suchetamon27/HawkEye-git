import { describe, expect, it } from "vitest";
import { nextAction } from "./nextAction";
import { bugResult, docResult, incompleteResult, questionResult } from "./test/fixtures";

describe("nextAction", () => {
  it("is deterministic and ordered: missing info, review, duplicate, ready", () => {
    expect(nextAction(incompleteResult).kind).toBe("request_info");
    expect(nextAction(questionResult).kind).toBe("human_review");
    const dup = { ...bugResult, duplicates: { ...bugResult.duplicates, candidates: [{ ...bugResult.duplicates.candidates[0], similarity: 0.7 }] } };
    expect(nextAction(dup)).toEqual({ kind: "inspect_duplicate", text: "Compare with #42209 before triaging; it is textually similar (unverified)." });
    expect(nextAction(bugResult).kind).toBe("ready");
  });

  it("asks for manual verification instead of 'ready' when the Documentation domain-shift warning is present", () => {
    expect(nextAction(docResult)).toEqual({ kind: "verify_label", text: "Verify the Documentation label manually (cross-repository domain-shift warning) before triaging." });
  });
});
