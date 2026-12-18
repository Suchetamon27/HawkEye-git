import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "./App";
import { metricsResponse, routeFetch } from "./test/fixtures";

describe("App", () => {
  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
    localStorage.removeItem("hawkeye.sidebar.collapsed");
  });

  it("shows the project name and reports a healthy API", async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({ status: "ok" }),
    });
    vi.stubGlobal("fetch", fetchMock);

    render(<App />);

    expect(
      screen.getByRole("heading", { name: "HawkEye-git" }).textContent,
    ).toBe("HawkEye-git");
    await waitFor(() => {
      expect(screen.getByText("API connected").textContent).toBe(
        "API connected",
      );
    });
    expect(fetchMock).toHaveBeenCalledWith(
      "http://localhost:8000/health",
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    );
  });

  it("collapses the desktop sidebar and persists the preference", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, json: async () => ({ status: "ok" }) }));
    localStorage.removeItem("hawkeye.sidebar.collapsed");
    render(<App />);
    const sidebar = screen.getByTestId("desktop-sidebar");
    expect(sidebar.getAttribute("data-collapsed")).toBe("false");
    fireEvent.click(screen.getByRole("button", { name: "Collapse sidebar" }));
    expect(sidebar.getAttribute("data-collapsed")).toBe("true");
    expect(localStorage.getItem("hawkeye.sidebar.collapsed")).toBe("1");
    expect(screen.getByRole("button", { name: "Model Evidence" })).toBeTruthy();
  });

  it("opens the mobile drawer and closes it with Escape or the backdrop", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, json: async () => ({ status: "ok" }) }));
    render(<App />);
    fireEvent.click(screen.getByRole("button", { name: "Open navigation" }));
    expect(screen.getByRole("dialog", { name: "Navigation" })).toBeTruthy();
    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.queryByRole("dialog", { name: "Navigation" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Open navigation" }));
    fireEvent.click(screen.getByRole("button", { name: "Dismiss navigation" }));
    expect(screen.queryByRole("dialog", { name: "Navigation" })).toBeNull();
  });

  it("offers a retry when the API is down and switches views", async () => {
    let up = false;
    const fetchMock = vi.fn(
      routeFetch({
        "/health": () => {
          if (!up) throw new TypeError("Failed to fetch");
          return { status: "ok" };
        },
        "/model/metrics": () => metricsResponse,
      }),
    );
    vi.stubGlobal("fetch", fetchMock);
    render(<App />);
    const retry = await screen.findByRole("button", { name: /API unavailable/ });
    up = true;
    fireEvent.click(retry);
    await screen.findByText("API connected");

    fireEvent.click(screen.getByRole("button", { name: /Model Evidence/ }));
    await screen.findByText("Calibrated LinearSVC");
  });
});
