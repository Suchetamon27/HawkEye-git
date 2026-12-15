import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { metricsResponse, routeFetch } from "../test/fixtures";
import { Evidence } from "./Evidence";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("Model Evidence", () => {
  it("renders only values returned by /model/metrics", async () => {
    vi.stubGlobal("fetch", vi.fn(routeFetch({ "/model/metrics": () => metricsResponse })));
    render(<Evidence />);
    await screen.findByText("Calibrated LinearSVC");
    expect(screen.getAllByText("0.2220").length).toBeGreaterThan(0);
    expect(screen.getByText("Logistic Regression")).toBeTruthy();
    const cm = screen.getByRole("table", { name: "Confusion matrix" });
    expect(within(cm).getAllByRole("cell").map((c) => c.textContent)).toEqual(["7", "1", "3", "0"]);
    expect(screen.getByText(/Frappe Documentation: small sample/)).toBeTruthy();
    expect(screen.getByText("0.1404")).toBeTruthy();
    expect(screen.getByText(/always routed to human review/)).toBeTruthy();
    expect(screen.getByText("not measured")).toBeTruthy();
    expect(screen.getByText("aaa111")).toBeTruthy();
    expect(screen.queryByText("doc limit")).toBeNull();
  });
});
