import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { activityResponse, authAnonymous, authMe, dashboardSummary, json, routeFetch } from "../test/fixtures";
import { Activity } from "./Activity";
import { Overview } from "./Overview";
import { App } from "../App";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("Overview", () => {
  it("renders every figure from the API payload", async () => {
    const fetchMock = vi.fn(routeFetch({ "/dashboard/summary": () => dashboardSummary }));
    vi.stubGlobal("fetch", fetchMock);
    render(<Overview onOpenApprovals={() => {}} onOpenActivity={() => {}} />);

    const totals = await screen.findByTestId("overview-totals");
    expect(within(totals).getByText("3", { selector: "p.font-mono, p" })).toBeTruthy();
    expect(within(totals).getByText("5")).toBeTruthy();
    expect(screen.getByText("Every number below is computed from the approval database, not hard-coded.")).toBeTruthy();
    // The heuristic priority count is labelled as a heuristic, never as a validated model output.
    expect(screen.getByText("weighted heuristic recommendation")).toBeTruthy();
    expect(within(screen.getByTestId("priority-distribution")).getByText("critical")).toBeTruthy();
    expect(within(screen.getByTestId("category-distribution")).getByText("withheld (review)")).toBeTruthy();
    expect(within(screen.getByTestId("recent-activity")).getByText(/Approved add_label/)).toBeTruthy();
  });

  it("navigates to approvals from the pending tile and to activity from View all", async () => {
    vi.stubGlobal("fetch", vi.fn(routeFetch({ "/dashboard/summary": () => dashboardSummary })));
    const onOpenApprovals = vi.fn();
    const onOpenActivity = vi.fn();
    render(<Overview onOpenApprovals={onOpenApprovals} onOpenActivity={onOpenActivity} />);
    await screen.findByTestId("overview-totals");
    fireEvent.click(screen.getByRole("button", { name: /Pending approvals/ }));
    expect(onOpenApprovals).toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "View all" }));
    expect(onOpenActivity).toHaveBeenCalled();
  });

  it("shows an error instead of zeros when the summary request fails", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(json({ detail: "database unavailable" }, 503)),
    );
    render(<Overview onOpenApprovals={() => {}} onOpenActivity={() => {}} />);
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toMatch(/database unavailable/);
    expect(screen.queryByTestId("overview-totals")).toBeNull();
  });
});

describe("Activity", () => {
  const deliveries = {
    total: 1,
    limit: 50,
    offset: 0,
    items: [
      { id: 1, delivery_id: "d-1", event: "issues", action: "opened", repository: "frappe/erpnext", issue_number: 42, signature_verified: true, status: "processed", received_at: "2026-12-18T10:00:00Z", processed_at: "2026-12-18T10:00:02Z", error: null },
      { id: 2, delivery_id: "d-2", event: "issues", action: "opened", repository: "frappe/erpnext", issue_number: 43, signature_verified: false, status: "rejected", received_at: "2026-12-18T10:01:00Z", processed_at: null, error: "invalid signature" },
    ],
  };

  it("lists audit events newest-first with actor and payload detail", async () => {
    const fetchMock = vi.fn(routeFetch({ "/activity": () => activityResponse, "/webhooks/deliveries": () => deliveries }));
    vi.stubGlobal("fetch", fetchMock);
    render(<Activity />);
    const list = await screen.findByTestId("activity-list");
    const rows = within(list).getAllByRole("listitem");
    expect(rows[0].textContent).toMatch(/Approved add_label/);
    expect(rows[0].textContent).toMatch(/maintainer \(maintainer\)/);
    expect(rows[1].textContent).toMatch(/system \(system\)/);
    expect(within(rows[0]).getByText("Payload detail")).toBeTruthy();
  });

  it("filters the audit trail by event type", async () => {
    const fetchMock = vi.fn(routeFetch({ "/activity": () => activityResponse, "/webhooks/deliveries": () => deliveries }));
    vi.stubGlobal("fetch", fetchMock);
    render(<Activity />);
    await screen.findByTestId("activity-list");
    fireEvent.change(screen.getByLabelText("Event type"), { target: { value: "github.executed" } });
    await waitFor(() => expect(fetchMock.mock.calls.some(([u]) => String(u).includes("event_type=github.executed"))).toBe(true));
  });

  it("shows webhook deliveries with signature verification status", async () => {
    vi.stubGlobal("fetch", vi.fn(routeFetch({ "/activity": () => activityResponse, "/webhooks/deliveries": () => deliveries })));
    render(<Activity />);
    await screen.findByTestId("activity-list");
    fireEvent.click(screen.getByRole("tab", { name: /Webhook/ }));
    const table = await screen.findByRole("table", { name: "Webhook deliveries" });
    expect(within(table).getByText("d-1")).toBeTruthy();
    expect(within(table).getByText("verified")).toBeTruthy();
    expect(within(table).getByText("failed")).toBeTruthy();
  });
});

describe("App shell auth gate", () => {
  const routes = {
    "/health": () => ({ status: "ok" }),
    "/auth/me": () => authAnonymous,
    "/triage": () => ({}),
  };

  it("opens on the Issue Analyzer and hides maintainer views behind sign-in", async () => {
    vi.stubGlobal("fetch", vi.fn(routeFetch(routes)));
    render(<App />);
    // The analyzer (no auth needed) is the landing view.
    expect(await screen.findByRole("heading", { name: "Issue Analyzer" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Approvals" }));
    expect(await screen.findByRole("heading", { name: "Maintainer sign-in" })).toBeTruthy();
    expect(screen.queryByTestId("approval-detail")).toBeNull();
  });

  it("shows the maintainer workspace once a session exists", async () => {
    vi.stubGlobal("fetch", vi.fn(routeFetch({ ...routes, "/auth/me": () => authMe, "/dashboard/summary": () => dashboardSummary })));
    render(<App />);
    expect(await screen.findByRole("heading", { name: "Issue Analyzer" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Overview" }));
    expect(await screen.findByTestId("overview-totals")).toBeTruthy();
    expect(screen.queryByRole("heading", { name: "Maintainer sign-in" })).toBeNull();
  });

  it("keeps the snapshot queue reachable without signing in", async () => {
    // The real /demo/issues payload nests a `snapshot` object (see demoResponse above).
    // A flat stub made DemoQueue crash on `snapshot.repo`; the malformed shape is only
    // reachable once the fetch resolves, so this test waits for that resolution too.
    const emptyDemo = {
      snapshot: { version: "erpnext-open-v1", repo: "frappe/erpnext", fetched_at: "2026-12-15T11:11:45Z", source: "search", total_open_at_fetch: 1475, note: "" },
      total: 0,
      offset: 0,
      limit: 30,
      items: [],
    };
    vi.stubGlobal("fetch", vi.fn(routeFetch({ ...routes, "/demo/issues": () => emptyDemo })));
    render(<App />);
    await screen.findByRole("heading", { name: "Issue Analyzer" });
    fireEvent.click(screen.getByRole("button", { name: "Snapshot & Live Queue" }));
    expect(await screen.findByRole("heading", { name: /Snapshot|Queue|Demo/i })).toBeTruthy();
    // Resolve the snapshot fetch and assert on the rendered payload: an empty snapshot
    // must render its summary line, not throw.
    expect(await screen.findByText(/0 newest open/)).toBeTruthy();
    // An empty snapshot renders no list and no selection prompt yet — nothing throws.
    expect(screen.queryByRole("list", { name: "Issues" })).toBeNull();
  });
});
