import { CloudOff, Loader2, RotateCw, TimerOff, TriangleAlert } from "lucide-react";
import type { ApiError } from "../api";

export function RequestStatus({ loading, slow, error, onRetry, label = "Working" }: { loading: boolean; slow: boolean; error: ApiError | null; onRetry?: () => void; label?: string }) {
  if (loading) {
    return (
      <div role="status" className="glass-panel space-y-3 rounded-2xl p-4 text-sm">
        <div className="flex items-start gap-3">
          <Loader2 className="mt-0.5 h-4 w-4 shrink-0 animate-spin text-accent" aria-hidden />
          <div>
            <p>{label}…</p>
            {slow && <p className="mt-1 text-muted">Waking up inference engine... The free-tier API can take up to a minute to start.</p>}
          </div>
        </div>
        <div className="grid gap-2" aria-hidden>
          <div className="skeleton h-3 w-2/3 rounded-full" />
          <div className="skeleton h-3 w-1/2 rounded-full" />
        </div>
      </div>
    );
  }
  if (!error) return null;
  const Icon = error.kind === "offline" ? CloudOff : error.kind === "timeout" ? TimerOff : TriangleAlert;
  const title = error.kind === "offline" ? "API unreachable" : error.kind === "timeout" ? "Request timed out" : `Request failed${error.status ? ` (HTTP ${error.status})` : ""}`;
  return (
    <div role="alert" className="flex flex-wrap items-start gap-3 rounded-2xl border border-danger/40 bg-danger/10 p-4 text-sm">
      <Icon className="mt-0.5 h-4 w-4 shrink-0 text-danger" aria-hidden />
      <div className="min-w-0 flex-1">
        <p className="font-medium text-danger">{title}</p>
        <p className="mt-1 text-danger/80">{error.message}</p>
        <p className="mt-1 text-muted">No result is shown: HawkEye never substitutes a category when the API fails.</p>
      </div>
      {onRetry && (
        <button type="button" onClick={onRetry} className="inline-flex items-center gap-1.5 rounded-xl border border-line bg-raised px-3 py-1.5 text-xs hover:border-accent/60">
          <RotateCw className="h-3.5 w-3.5" aria-hidden /> Retry
        </button>
      )}
    </div>
  );
}
