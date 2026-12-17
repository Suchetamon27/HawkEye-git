import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { approvalApproved, approvalExecuted, approvalPending, approvalsResponse, json, routeFetch } from "../test/fixtures";
import { Approvals } from "./Approvals";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

type Handler = (init?: RequestInit) => unknown | Promise<unknown>;

function setup(routes: Record<string, Handler>, csrf: string | null = "csrf-test-token") {
  const fetchMock = vi.fn(routeFetch({ "/approvals": () => approvalsResponse, ...routes }));
  vi.stubGlobal("fetch", fetchMock);
  render(<Approvals csrf={csrf} />);
  return fetchMock;
}

const calls = (m: ReturnType<typeof vi.fn>, suffix: string) => m.mock.calls.filter(([u]) => String(u).endsWith(suffix));

describe("Approvals", () => {
  it("lists pending proposals and lets a maintainer select individual actions", async () => {
    const fetchMock = setup({});
    await screen.findByText("Sales Invoice submit fails with ValidationError");
    fireEvent.click(screen.getByRole("button", { name: /frappe\/erpnext#42/ }));

    const detail = await screen.findByTestId("approval-detail");
    const approve = within(detail).getByRole("button", { name: /Approve 0 selected/ });
    expect((approve as HTMLButtonElement).disabled).toBe(true);

    // Only the label action is selected; the comment stays unapproved.
    fireEvent.click(within(detail).getByRole("checkbox", { name: /Select Add label/ }));
    const enabled = within(detail).getByRole("button", { name: /Approve 1 selected/ });
    expect((enabled as HTMLButtonElement).disabled).toBe(false);
    expect((within(detail).getByRole("checkbox", { name: /Select Post comment/ }) as HTMLInputElement).checked).toBe(false);

    fireEvent.click(enabled);
    await waitFor(() => expect(calls(fetchMock, "/approvals/7/approve").length).toBe(1));
    const [url, init] = calls(fetchMock, "/approvals/7/approve")[0];
    expect(String(url)).toContain("/approvals/7/approve");
    expect(JSON.parse(String(init?.body))).toEqual({ action_ids: [11], note: null });
    expect(init?.method).toBe("POST");
    expect((init?.headers as Record<string, string>)["X-CSRF-Token"]).toBe("csrf-test-token");
  });

  it("shows the prediction, evidence and duplicate candidates with the unverified note", async () => {
    setup({});
    await screen.findByText("Sales Invoice submit fails with ValidationError");
    fireEvent.click(screen.getByRole("button", { name: /frappe\/erpnext#42/ }));
    const detail = await screen.findByTestId("approval-detail");
    expect(within(detail).getByText("0.9101")).toBeTruthy();
    expect(within(detail).getAllByText("triage-v1").length).toBeGreaterThan(0);
    expect(within(detail).getByRole("link", { name: /frappe\/erpnext#42209/ })).toBeTruthy();
    expect(within(detail).getByText(/never closes or marks an issue as a duplicate/)).toBeTruthy();
    expect(within(detail).getByText("bug")).toBeTruthy();
    expect(within(detail).getByText(/weighted heuristic/)).toBeTruthy();
  });

  it("rejects a whole proposal and never offers execution afterwards", async () => {
    const fetchMock = setup({ "/approvals/7/reject": () => ({ ...approvalPending, state: "REJECTED" }) });
    await screen.findByText("Sales Invoice submit fails with ValidationError");
    fireEvent.click(screen.getByRole("button", { name: /frappe\/erpnext#42/ }));
    const detail = await screen.findByTestId("approval-detail");
    fireEvent.click(within(detail).getByRole("button", { name: /Reject proposal/ }));
    await waitFor(() => expect(screen.getByText("Rejected. This proposal can never be executed.")).toBeTruthy());
    expect(screen.queryByRole("button", { name: /Execute approved actions/ })).toBeNull();
    expect(screen.getByText(/Rejected proposals are never executable/)).toBeTruthy();
  });

  it("executes approved actions and shows the GitHub result", async () => {
    const routes = {
      "/approvals": () => ({ ...approvalsResponse, items: [approvalApproved], counts: { APPROVED: 1 } }),
      "/approvals/7/execute": () => ({
        ...approvalExecuted,
        execution: {
          proposal_state: "EXECUTED",
          executed: [{ action_id: 11, kind: "add_label", payload: { label: "bug" }, object_url: "https://github.com/frappe/erpnext/issues/42" }],
          failed: [],
          skipped: [],
          error: null,
        },
      }),
    };
    const fetchMock = setup(routes);
    await screen.findByText("Sales Invoice submit fails with ValidationError");
    fireEvent.click(screen.getByRole("button", { name: /frappe\/erpnext#42/ }));
    const detail = await screen.findByTestId("approval-detail");
    fireEvent.click(within(detail).getByRole("button", { name: /Execute approved actions/ }));
    await waitFor(() => expect(calls(fetchMock, "/approvals/7/execute").length).toBe(1));
    await waitFor(() => expect(screen.getByTestId("execution-result")).toBeTruthy());
    expect(within(screen.getByTestId("execution-result")).getByText(/add_label "bug" applied to GitHub/)).toBeTruthy();
    expect(screen.getAllByText("EXECUTED").length).toBeGreaterThan(0);
  });

  it("shows a failed execution with its error and retry path", async () => {
    const routes = {
      "/approvals": () => ({ ...approvalsResponse, items: [{ ...approvalApproved, state: "FAILED" as const }], counts: { FAILED: 1 } }),
    };
    setup(routes);
    await screen.findByText("Sales Invoice submit fails with ValidationError");
    fireEvent.click(screen.getByRole("button", { name: /frappe\/erpnext#42/ }));
    const detail = await screen.findByTestId("approval-detail");
    expect(within(detail).getByText("FAILED")).toBeTruthy();
    // A failed proposal stays executable so the maintainer can retry.
    expect(within(detail).getByRole("button", { name: /Execute approved actions/ })).toBeTruthy();
  });

  it("reports API errors without pretending the action succeeded", async () => {
    setup({
      "/approvals/7/approve": () => json({ detail: "Proposal 7 is REJECTED and cannot be approved" }, 409),
    });
    await screen.findByText("Sales Invoice submit fails with ValidationError");
    fireEvent.click(screen.getByRole("button", { name: /frappe\/erpnext#42/ }));
    const detail = await screen.findByTestId("approval-detail");
    fireEvent.click(within(detail).getByRole("checkbox", { name: /Select Add label/ }));
    fireEvent.click(within(detail).getByRole("button", { name: /Approve 1 selected/ }));
    await waitFor(() => expect(screen.getByRole("alert").textContent).toMatch(/REJECTED/));
    expect(screen.queryByText(/Approved\. Execute/)).toBeNull();
    // Still PENDING locally: the UI did not assume success.
    expect(within(detail).getByText("PENDING")).toBeTruthy();
  });

  it("refuses to act without a CSRF token instead of firing a request", async () => {
    const fetchMock = setup({}, null);
    await screen.findByText("Sales Invoice submit fails with ValidationError");
    fireEvent.click(screen.getByRole("button", { name: /frappe\/erpnext#42/ }));
    const detail = await screen.findByTestId("approval-detail");
    const approve = within(detail).getByRole("button", { name: /Approve 0 selected/ }) as HTMLButtonElement;
    expect(approve.disabled).toBe(true);
    expect(calls(fetchMock, "/approvals/7/approve").length).toBe(0);
  });

  it("lets a maintainer edit a proposed comment before approving", async () => {
    const edited = { ...approvalPending, actions: approvalPending.actions.map((a) => (a.id === 12 ? { ...a, payload: { ...a.payload, body: "Edited text" } } : a)) };
    const fetchMock = setup({ "/approvals/7/actions/12": () => edited });
    await screen.findByText("Sales Invoice submit fails with ValidationError");
    fireEvent.click(screen.getByRole("button", { name: /frappe\/erpnext#42/ }));
    const detail = await screen.findByTestId("approval-detail");
    const row = within(detail).getByTestId("action-12");
    fireEvent.click(within(row).getByRole("button", { name: /Edit/ }));
    fireEvent.change(within(row).getByLabelText("Edit comment"), { target: { value: "Edited text" } });
    fireEvent.click(within(row).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls(fetchMock, "/approvals/7/actions/12").length).toBe(1));
    const [, init] = calls(fetchMock, "/approvals/7/actions/12")[0];
    expect(init?.method).toBe("PATCH");
    expect(JSON.parse(String(init?.body))).toEqual({ payload: { body: "Edited text" } });
  });

  it("preselects a proposal passed in from the queue deep link", async () => {
    vi.stubGlobal("fetch", vi.fn(routeFetch({ "/approvals": () => approvalsResponse })));
    render(<Approvals csrf="csrf-test-token" initialProposalId={7} />);
    const detail = await screen.findByTestId("approval-detail");
    expect(within(detail).getByText("Sales Invoice submit fails with ValidationError")).toBeTruthy();
  });
});
