import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { json, queueItem, routeFetch } from "../test/fixtures";
import { Queue } from "./Queue";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const urls = (m: ReturnType<typeof vi.fn>) => m.mock.calls.map(([u]) => String(u));

function setup(items = [queueItem()], total?: number) {
  const fetchMock = vi.fn(routeFetch({ "/queue": () => ({ total: total ?? items.length, limit: 100, offset: 0, items }) }));
  vi.stubGlobal("fetch", fetchMock);
  const onOpenProposal = vi.fn();
  render(<Queue onOpenProposal={onOpenProposal} />);
  return { fetchMock, onOpenProposal };
}

describe("Triage Queue", () => {
  it("loads the stored queue and shows the priority score with its explanation", async () => {
    const { fetchMock } = setup();
    await screen.findByText("Stock ledger crash");
    expect(urls(fetchMock)[0]).toContain("/queue?limit=100");

    fireEvent.click(screen.getByRole("button", { name: /frappe\/erpnext#101/ }));
    const detail = await screen.findByTestId("queue-detail");
    expect(within(detail).getByText("61.0")).toBeTruthy();
    expect(within(detail).getByText("high")).toBeTruthy();
    // Priority is a weighted heuristic, and the UI says so rather than implying a trained model.
    expect(within(detail).getByText(/Weighted heuristic: not a trained model/)).toBeTruthy();
    expect(within(detail).getByText("Model's top class is Bug.")).toBeTruthy();
  });

  it("sends the category, priority and review filters to the server", async () => {
    const { fetchMock } = setup();
    await screen.findByText("Stock ledger crash");

    fireEvent.click(screen.getByRole("button", { name: "Bug" }));
    await waitFor(() => expect(urls(fetchMock).some((u) => u.includes("category=Bug"))).toBe(true));

    fireEvent.click(screen.getByRole("button", { name: "high priority" }));
    await waitFor(() => expect(urls(fetchMock).some((u) => u.includes("priority=high"))).toBe(true));

    fireEvent.click(screen.getByRole("button", { name: "Needs review" }));
    await waitFor(() => expect(urls(fetchMock).some((u) => u.includes("review=true"))).toBe(true));

    fireEvent.click(screen.getByRole("button", { name: "Duplicate hints" }));
    await waitFor(() => expect(urls(fetchMock).some((u) => u.includes("duplicates=true"))).toBe(true));

    // Filters accumulate instead of replacing one another.
    const last = urls(fetchMock)[urls(fetchMock).length - 1]!;
    expect(last).toContain("category=Bug");
    expect(last).toContain("priority=high");
    expect(last).toContain("review=true");
    expect(last).toContain("duplicates=true");
  });

  it("filters by approval state, including issues received without a proposal", async () => {
    const { fetchMock } = setup();
    await screen.findByText("Stock ledger crash");
    fireEvent.click(screen.getByRole("button", { name: "pending" }));
    await waitFor(() => expect(urls(fetchMock).some((u) => u.includes("approval=PENDING"))).toBe(true));
    fireEvent.click(screen.getByRole("button", { name: "No proposal" }));
    await waitFor(() => expect(urls(fetchMock).some((u) => u.includes("approval=none"))).toBe(true));
    // "all" must not send an approval parameter at all.
    fireEvent.click(screen.getByRole("button", { name: "Any approval" }));
    await waitFor(() => expect(urls(fetchMock)[urls(fetchMock).length - 1]).not.toContain("approval="));
  });

  it("searches on submit, trimming the term", async () => {
    const { fetchMock } = setup();
    await screen.findByText("Stock ledger crash");
    fireEvent.change(screen.getByLabelText("Search issues"), { target: { value: "  ledger  " } });
    fireEvent.click(screen.getByRole("button", { name: "Search" }));
    await waitFor(() => expect(urls(fetchMock).some((u) => u.includes("search=ledger"))).toBe(true));
  });

  it("explains an empty result and distinguishes it from an empty queue", async () => {
    setup([], 0);
    expect(await screen.findByText("No issues have arrived through the webhook yet.")).toBeTruthy();
    cleanup();

    setup([], 4);
    expect(await screen.findByText("No issues match these filters.")).toBeTruthy();
  });

  it("shows a retryable error instead of an empty list when the API fails", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(json({ detail: "boom" }, 500))
      .mockResolvedValueOnce({ ok: true, status: 200, json: async () => ({ total: 1, limit: 100, offset: 0, items: [queueItem()] }), headers: { get: () => null } });
    vi.stubGlobal("fetch", fetchMock);
    render(<Queue />);
    expect(await screen.findByRole("alert")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /Retry/ }));
    expect(await screen.findByText("Stock ledger crash")).toBeTruthy();
  });

  it("surfaces the approval state and links to the approval for an issue", async () => {
    const { onOpenProposal } = setup();
    await screen.findByText("Stock ledger crash");
    fireEvent.click(screen.getByRole("button", { name: /frappe\/erpnext#101/ }));
    const detail = await screen.findByTestId("queue-detail");
    // Duplicate candidates are hints only; the UI states that explicitly.
    expect(within(detail).getByText(/never marks or closes an issue as a duplicate/)).toBeTruthy();
    const link = await within(detail).findByRole("button", { name: /Open in Approvals/ });
    fireEvent.click(link);
    expect(onOpenProposal).toHaveBeenCalledWith(7);
  });

  it("does not leak an unapproved category label for issues withheld for review", async () => {
    const withheld = queueItem({ category: null, review_status: "needs_review", review_reasons: ["below_threshold"], confidence: 0.41, priority_level: "medium", priority_score: 41 });
    setup([withheld]);
    await screen.findByText("Stock ledger crash");
    fireEvent.click(screen.getByRole("button", { name: /frappe\/erpnext#101/ }));
    const detail = await screen.findByTestId("queue-detail");
    expect(within(detail).getByText(/withheld/i)).toBeTruthy();
    expect(within(detail).getByText(/below.threshold/i)).toBeTruthy();
    expect(within(detail).getByText("0.4100")).toBeTruthy();
  });
});
