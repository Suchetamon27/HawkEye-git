import type {
  ActivityResponse,
  ApprovalDetail,
  ApprovalsResponse,
  AuthMe,
  DashboardSummary,
  DemoIssuesResponse,
  FeedbackInput,
  GithubIssue,
  Health,
  ModelMetrics,
  QueueResponse,
  RepoIssuesResponse,
  TriageInput,
  TriageResponse,
  WebhookDeliveriesResponse,
} from "./types";

export const API_BASE = (import.meta.env.VITE_API_BASE_URL || "http://localhost:8000").replace(/\/+$/, "");
export const REQUEST_TIMEOUT_MS = 60_000;

export type ApiErrorKind = "offline" | "timeout" | "http";

export class ApiError extends Error {
  constructor(
    public kind: ApiErrorKind,
    message: string,
    public status?: number,
    public code?: string,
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

/** Session token kept in memory only (third-party cookies are blocked by some browsers). */
let sessionToken: string | null = null;

export function setSessionToken(token: string | null): void {
  sessionToken = token;
}

export function getSessionToken(): string | null {
  return sessionToken;
}

function withSession(init: RequestInit = {}): RequestInit {
  if (!sessionToken) return init;
  const headers = new Headers(init.headers);
  if (!headers.has("Authorization")) headers.set("Authorization", `Bearer ${sessionToken}`);
  return { ...init, headers };
}

export async function apiFetch<T>(path: string, init: RequestInit = {}, timeoutMs = REQUEST_TIMEOUT_MS): Promise<T> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    let res: Response;
    try {
      res = await fetch(`${API_BASE}${path}`, { ...withSession(init), credentials: "include", signal: controller.signal });
    } catch {
      if (controller.signal.aborted) throw new ApiError("timeout", `The API did not respond within ${timeoutMs / 1000} seconds.`);
      throw new ApiError("offline", "Cannot reach the HawkEye API. It may be offline or still starting.");
    }
    if (!res.ok) throw new ApiError("http", await errorDetail(res), res.status, res.headers.get("x-error-code") ?? undefined);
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

// ---- automation / approvals -------------------------------------------------------

function authHeaders(csrf: string | null): Record<string, string> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (csrf) headers["X-CSRF-Token"] = csrf;
  if (sessionToken) headers["Authorization"] = `Bearer ${sessionToken}`;
  return headers;
}

export async function apiSend<T>(path: string, method: string, body: unknown, csrf: string | null): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    method,
    credentials: "include",
    headers: authHeaders(csrf),
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!res.ok) throw new ApiError("http", await errorDetail(res), res.status, res.headers.get("x-error-code") ?? undefined);
  return (await res.json()) as T;
}

export const getAuthMe = () => apiFetch<AuthMe>("/auth/me");
export const postDevLogin = (login: string) => apiSend<AuthMe>("/auth/login", "POST", { login }, null);
export const postLogout = (csrf: string) => apiSend<{ authenticated: boolean }>("/auth/logout", "POST", {}, csrf);
export const getGithubAuthorizeUrl = () => apiFetch<{ authorize_url: string; state: string }>("/auth/github/authorize");

export const getDashboardSummary = () => apiFetch<DashboardSummary>("/dashboard/summary");
export const getQueue = (params: Record<string, string | number | boolean | undefined>) => {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== "") q.set(k, String(v));
  return apiFetch<QueueResponse>(`/queue?${q}`);
};
export const getActivity = (limit = 50, eventType?: string) =>
  apiFetch<ActivityResponse>(`/activity?${new URLSearchParams({ limit: String(limit), ...(eventType ? { event_type: eventType } : {}) })}`);
export const getApprovals = (state?: string) => apiFetch<ApprovalsResponse>(`/approvals?${new URLSearchParams(state ? { state } : {})}`);
export const getApproval = (id: number) => apiFetch<ApprovalDetail>(`/approvals/${id}`);
export const approveActions = (id: number, actionIds: number[], note: string | null, csrf: string) =>
  apiSend<ApprovalDetail>(`/approvals/${id}/approve`, "POST", { action_ids: actionIds, note }, csrf);
export const rejectProposal = (id: number, note: string | null, csrf: string) => apiSend<ApprovalDetail>(`/approvals/${id}/reject`, "POST", { note }, csrf);
export const revokeProposal = (id: number, note: string | null, csrf: string) => apiSend<ApprovalDetail>(`/approvals/${id}/revoke`, "POST", { note }, csrf);
export const executeProposal = (id: number, csrf: string) => apiSend<ApprovalDetail>(`/approvals/${id}/execute`, "POST", {}, csrf);
export const editAction = (id: number, actionId: number, payload: Record<string, string>, csrf: string) =>
  apiSend<ApprovalDetail>(`/approvals/${id}/actions/${actionId}`, "PATCH", { payload }, csrf);
export const removeAction = (id: number, actionId: number, csrf: string) =>
  apiSend<ApprovalDetail>(`/approvals/${id}/actions/${actionId}`, "DELETE", undefined, csrf);
export const sendFeedback = (id: number, input: FeedbackInput, csrf: string) =>
  apiSend<{ id: number }>(`/approvals/${id}/feedback`, "POST", input, csrf);
export const getWebhookDeliveries = () => apiFetch<WebhookDeliveriesResponse>("/webhooks/deliveries");
