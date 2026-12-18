import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { demoResponse, json, routeFetch } from "../test/fixtures";
import { DemoQueue } from "./DemoQueue";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("Snapshot & Live Queue (unchanged read-only view)", () => {
  it("loads the snapshot, filters with real counts and opens an issue", async () => {
    const fetchMock = vi.fn(routeFetch({ "/demo/issues": () => demoResponse }));
    vi.stubGlobal("fetch", fetchMock);
    render(<DemoQueue onRepoChange={() => {}} />);
    await screen.findByText("Stock ledger crash");
    expect(String(fetchMock.mock.calls[0][0])).toContain("/demo/issues?limit=30&triage=true");
    expect(screen.getByRole("button", { name: "All (2)" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Bug (1)" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Question/Support (1)" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Needs review (1)" })).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Needs review (1)" }));
    const issues = screen.queryByRole("table", { name: "Issues" }) ?? screen.getByRole("list", { name: "Issues" });
    expect(within(issues).queryByText("Stock ledger crash")).toBeNull();
    expect(within(issues).getByText("Review · Question/Support?")).toBeTruthy();

    fireEvent.click(within(issues).getByText("How to print?"));
    expect(screen.getByText("Human review required — category withheld")).toBeTruthy();
    expect(screen.getByRole("link", { name: /frappe\/erpnext#102/ })).toBeTruthy();
  });

  it("validates the live repository and reports GitHub errors", async () => {
    const fetchMock = vi.fn(routeFetch({ "/demo/issues": () => demoResponse, "/github/repo-issues": () => json({ detail: "Repository not found on GitHub, or not public." }, 404) }));
    vi.stubGlobal("fetch", fetchMock);
    const onRepoChange = vi.fn();
    render(<DemoQueue onRepoChange={onRepoChange} />);
    await screen.findByText("Stock ledger crash");
    fireEvent.click(screen.getByRole("tab", { name: /Live repository/ }));
    fireEvent.change(screen.getByLabelText("Public repository"), { target: { value: "bad" } });
    fireEvent.click(screen.getByRole("button", { name: /Load 25/ }));
    expect(screen.getByText(/Use the form owner\/name/)).toBeTruthy();
    expect(fetchMock).toHaveBeenCalledTimes(1);

    fireEvent.change(screen.getByLabelText("Public repository"), { target: { value: "nobody/nothing" } });
    fireEvent.click(screen.getByRole("button", { name: /Load 25/ }));
    await screen.findByText("Request failed (HTTP 404)");
    expect(String(fetchMock.mock.calls[1][0])).toContain("/github/repo-issues?repo=nobody%2Fnothing&limit=25&triage=true");
    expect(onRepoChange).toHaveBeenCalledWith("nobody/nothing");
  });
});
