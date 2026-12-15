import type { DemoIssuesResponse, GithubIssue, Health, ModelMetrics, RepoIssuesResponse, TriageInput, TriageResponse } from "./types";

export const API_BASE = (import.meta.env.VITE_API_BASE_URL || "http://localhost:8000").replace(/\/+$/, "");
export const REQUEST_TIMEOUT_MS = 60_000;

export type ApiErrorKind = "offline" | "timeout" | "http";

export class ApiError extends Error {
  constructor(
    public kind: ApiErrorKind,
    message: string,
    public status?: number,
  ) {
    super(message);
  }
}

export function toApiError(e: unknown): ApiError {
  return e instanceof ApiError ? e : new ApiError("offline", e instanceof Error ? e.message : String(e));
}

async function errorDetail(res: Response): Promise<string> {
  try {
    const body = await res.json();
    if (typeof body.detail === "string") return body.detail;
    if (Array.isArray(body.detail)) return body.detail.map((d: { msg?: string }) => d.msg).filter(Boolean).join("; ");
  } catch {
    // non-JSON error body
  }
  return `HTTP ${res.status}`;
}

export async function apiFetch<T>(path: string, init: RequestInit = {}, timeoutMs = REQUEST_TIMEOUT_MS): Promise<T> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    let res: Response;
    try {
      res = await fetch(`${API_BASE}${path}`, { ...init, signal: controller.signal });
    } catch {
      if (controller.signal.aborted) throw new ApiError("timeout", `The API did not respond within ${timeoutMs / 1000} seconds.`);
      throw new ApiError("offline", "Cannot reach the HawkEye API. It may be offline or still starting.");
    }
    if (!res.ok) throw new ApiError("http", await errorDetail(res), res.status);
    return (await res.json()) as T;
  } finally {
    clearTimeout(timer);
  }
}

export const getHealth = () => apiFetch<Health>("/health");

export const triageIssue = (input: TriageInput) =>
  apiFetch<TriageResponse>("/triage", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
  });

export const fetchGithubIssue = (url: string) => apiFetch<GithubIssue>(`/github/issue?${new URLSearchParams({ url })}`);

export const fetchRepoIssues = (repo: string, limit = 25) =>
  apiFetch<RepoIssuesResponse>(`/github/repo-issues?${new URLSearchParams({ repo, limit: String(limit), triage: "true" })}`);

export const fetchDemoIssues = (limit = 30) =>
  apiFetch<DemoIssuesResponse>(`/demo/issues?${new URLSearchParams({ limit: String(limit), triage: "true" })}`);

export const fetchMetrics = () => apiFetch<ModelMetrics>("/model/metrics");
