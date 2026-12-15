import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { bugResult, docResult, incompleteResult, json, questionResult, routeFetch } from "../test/fixtures";
import type { TriageResponse } from "../types";
import { Analyzer } from "./Analyzer";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

function setup(routes: Parameters<typeof routeFetch>[0]) {
  const fetchMock = vi.fn(routeFetch(routes));
  vi.stubGlobal("fetch", fetchMock);
  const onRepoChange = vi.fn();
  render(<Analyzer onRepoChange={onRepoChange} />);
  return { fetchMock, onRepoChange };
}

const type = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
const analyse = () => fireEvent.click(screen.getByRole("button", { name: /Analyse Issue/ }));
const triageCalls = (m: ReturnType<typeof vi.fn>) => m.mock.calls.filter(([u]) => String(u).endsWith("/triage"));

describe("Issue Analyzer", () => {
  it("validates the form before calling the API", () => {
    const { fetchMock } = setup({});
    type("Repository", "not a repo");
    analyse();
    expect(screen.getByText("Title is required.")).toBeTruthy();
    expect(screen.getByText(/Use the form owner\/name/)).toBeTruthy();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("renders a confident classification, tokens, urgency rules, completeness and duplicates from the API", async () => {
    const { fetchMock, onRepoChange } = setup({ "/triage": () => bugResult });
    type("Issue title", "Sales Invoice fails");
    analyse();
    await screen.findByText("Model classification: Bug");
    const [, init] = triageCalls(fetchMock)[0];
    expect(JSON.parse(String(init?.body))).toEqual({ title: "Sales Invoice fails", body: "", repo: "frappe/erpnext" });
    expect(onRepoChange).toHaveBeenCalledWith("frappe/erpnext");

    const terms = within(screen.getByTestId("top-terms")).getAllByRole("listitem");
    expect(terms.map((t) => t.textContent?.split(" ")[0])).toEqual(["frappe", "v15", "after", "erpnext", "fails"]);
    expect(screen.getAllByText("0.9169").length).toBeGreaterThan(0);

    const urgency = screen.getByRole("region", { name: "Rules-Based Urgency Recommendation" });
    expect(within(urgency).getByText("Regression")).toBeTruthy();
    expect(within(urgency).getByText('"after upgrading"')).toBeTruthy();
    expect(within(urgency).getByText("medium")).toBeTruthy();

    const checks = within(screen.getByTestId("completeness-checks")).getAllByRole("listitem");
    expect(checks.map((c) => c.dataset.status)).toEqual(["present", "present", "not_applicable", "not_applicable"]);
    expect(screen.getAllByText("Not checked / not applicable").length).toBe(2);

    const dup = screen.getByRole("region", { name: "Duplicate candidates" });
    expect(within(dup).getByText("Experimental (Similarity Retrieval)")).toBeTruthy();
    expect(within(dup).getByRole("link", { name: /frappe\/erpnext#42209/ }).getAttribute("href")).toBe("https://github.com/frappe/erpnext/issues/42209");
    expect(screen.getByTestId("next-action").dataset.kind).toBe("ready");
    expect(screen.getByTestId("next-action").textContent).toMatch(/Read-only/);
  });

  it("shows Question/Support abstention without substituting a category", async () => {
    setup({ "/triage": () => questionResult });
    fireEvent.click(screen.getByRole("button", { name: "Support question" }));
    await screen.findByText("Human review required — category withheld");
    expect(screen.queryByText(/Model classification:/)).toBeNull();
    expect(screen.getByText("Withheld")).toBeTruthy();
    expect(screen.getByText(/Question\/Support abstention/)).toBeTruthy();
    expect(screen.getByTestId("next-action").dataset.kind).toBe("human_review");
    expect(screen.getByTestId("duplicates-empty").textContent).toMatch(/No similar issues/);
  });

  it("keeps the Documentation domain-shift warning visible", async () => {
    setup({ "/triage": () => docResult });
    fireEvent.click(screen.getByRole("button", { name: "Frappe docs (domain shift)" }));
    await screen.findByTestId("warning-documentation_domain_shift");
    expect(screen.getByTestId("warning-documentation_domain_shift").textContent).toMatch(/domain-shift/);
    expect(screen.getByTestId("next-action").dataset.kind).toBe("verify_label");
  });

  it("lists missing information and recommends requesting it", async () => {
    setup({ "/triage": () => incompleteResult });
    fireEvent.click(screen.getByRole("button", { name: "Incomplete bug report" }));
    await screen.findByText("Required fields missing");
    expect(screen.getByText("Add the steps that reproduce the problem.")).toBeTruthy();
    expect(screen.getByText("Unanswered template sections")).toBeTruthy();
    expect(screen.getByTestId("next-action").dataset.kind).toBe("request_info");
    expect(screen.getByTestId("duplicates-empty").textContent).toMatch(/not loaded/);
  });

  it("recovers from an offline API with retry", async () => {
    let up = false;
    const { fetchMock } = setup({
      "/triage": () => {
        if (!up) throw new TypeError("Failed to fetch");
        return bugResult;
      },
    });
    type("Issue title", "Crash");
    analyse();
    await screen.findByText("API unreachable");
    expect(screen.queryByTestId("analysis-output")).toBeNull();
    up = true;
    fireEvent.click(screen.getByRole("button", { name: /Retry/ }));
    await screen.findByText("Model classification: Bug");
    expect(triageCalls(fetchMock)).toHaveLength(2);
  });

  it("shows the API error detail for HTTP failures", async () => {
    setup({ "/triage": () => json({ detail: "model artifact unavailable" }, 503) });
    type("Issue title", "Crash");
    analyse();
    await screen.findByText("Request failed (HTTP 503)");
    expect(screen.getByText("model artifact unavailable")).toBeTruthy();
  });

  it("locks double submits and shows the cold-start message after 4 seconds", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let resolve!: (r: TriageResponse) => void;
    const { fetchMock } = setup({ "/triage": () => new Promise<TriageResponse>((r) => (resolve = r)) });
    type("Issue title", "Crash");
    analyse();
    analyse();
    fireEvent.click(screen.getByRole("button", { name: "ERPNext bug" }));
    expect(triageCalls(fetchMock)).toHaveLength(1);
    expect((screen.getByRole("button", { name: /Analyse Issue/ }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.queryByText(/Waking up inference engine/)).toBeNull();
    await act(async () => {
      vi.advanceTimersByTime(4000);
    });
    expect(screen.getByText(/Waking up inference engine\.\.\./)).toBeTruthy();
    await act(async () => resolve(bugResult));
    await screen.findByText("Model classification: Bug");
    expect(screen.queryByText(/Waking up/)).toBeNull();
  });

  it("imports a GitHub issue URL, fills the form and triages it", async () => {
    const issue = { repo: "frappe/erpnext", number: 71813, title: "BOM usage", body: "Body text", html_url: "https://github.com/frappe/erpnext/issues/71813" };
    const { fetchMock } = setup({ "/github/issue": () => issue, "/triage": () => bugResult });
    fireEvent.click(screen.getByRole("tab", { name: /GitHub issue URL/ }));
    type("Public GitHub issue URL", "https://github.com/frappe/erpnext/pull/5");
    fireEvent.click(screen.getByRole("button", { name: /Fetch/ }));
    expect(screen.getByText(/pull request URL/)).toBeTruthy();
    expect(fetchMock).not.toHaveBeenCalled();

    type("Public GitHub issue URL", issue.html_url);
    fireEvent.click(screen.getByRole("button", { name: /Fetch/ }));
    await screen.findByText("Model classification: Bug");
    expect(String(fetchMock.mock.calls[0][0])).toContain("/github/issue?url=https%3A%2F%2Fgithub.com%2Ffrappe%2Ferpnext%2Fissues%2F71813");
    expect(JSON.parse(String(triageCalls(fetchMock)[0][1]?.body))).toMatchObject({ title: "BOM usage", body: "Body text", issue_number: 71813 });
    expect(screen.getByRole("link", { name: /frappe\/erpnext#71813/ })).toBeTruthy();
    fireEvent.click(screen.getByRole("tab", { name: /Manual entry/ }));
    expect((screen.getByLabelText("Issue title") as HTMLInputElement).value).toBe("BOM usage");
  });

  it("maps a GitHub rate limit to a clear error", async () => {
    setup({ "/github/issue": () => json({ detail: "GitHub rate limit reached. Try again later or set GITHUB_TOKEN on the server." }, 429) });
    fireEvent.click(screen.getByRole("tab", { name: /GitHub issue URL/ }));
    type("Public GitHub issue URL", "https://github.com/frappe/erpnext/issues/1");
    fireEvent.click(screen.getByRole("button", { name: /Fetch/ }));
    await screen.findByText("Request failed (HTTP 429)");
    expect(screen.getByText(/rate limit reached/)).toBeTruthy();
    await waitFor(() => expect(screen.queryByTestId("analysis-output")).toBeNull());
  });
});
