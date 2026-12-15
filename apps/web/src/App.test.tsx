import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "./App";
import { metricsResponse, routeFetch } from "./test/fixtures";

describe("App", () => {
  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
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
