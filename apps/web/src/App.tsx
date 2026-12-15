import { Activity, CircleCheck, CircleX, Github, ListChecks, Loader2, ScanSearch, ScrollText } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { getHealth } from "./api";
import type { Health } from "./types";
import { useSingleFlight } from "./useSingleFlight";
import { Analyzer } from "./views/Analyzer";
import { Evidence } from "./views/Evidence";
import { Queue } from "./views/Queue";

type View = "analyzer" | "queue" | "evidence";
const NAV: { id: View; label: string; short: string; Icon: typeof Activity }[] = [
  { id: "analyzer", label: "Issue Analyzer", short: "Analyzer", Icon: ScanSearch },
  { id: "queue", label: "Triage Queue", short: "Queue", Icon: ListChecks },
  { id: "evidence", label: "Model Evidence", short: "Evidence", Icon: ScrollText },
];

function HealthPill({ health, onRetry }: { health: ReturnType<typeof useSingleFlight<Health>>; onRetry: () => void }) {
  if (health.loading) {
    return (
      <span className="inline-flex items-center gap-1.5 rounded-full border border-line px-2.5 py-1 text-xs text-muted">
        <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden /> {health.slow ? "Waking up API…" : "Checking API"}
      </span>
    );
  }
  if (health.data?.status === "ok") {
    return (
      <span className="inline-flex items-center gap-1.5 rounded-full border border-accent/40 bg-accent/10 px-2.5 py-1 text-xs text-accent">
        <CircleCheck className="h-3.5 w-3.5" aria-hidden />
        <span>API connected</span>
      </span>
    );
  }
  return (
    <button type="button" onClick={onRetry} title="Retry health check" className="inline-flex items-center gap-1.5 rounded-full border border-red-400/40 bg-red-400/10 px-2.5 py-1 text-xs text-red-300 hover:border-red-300">
      <CircleX className="h-3.5 w-3.5" aria-hidden />
      <span>API unavailable · retry</span>
    </button>
  );
}

export function App() {
  const [view, setView] = useState<View>("analyzer");
  const [visited, setVisited] = useState<Set<View>>(() => new Set<View>(["analyzer"]));
  const [repoContext, setRepoContext] = useState("frappe/erpnext");
  const health = useSingleFlight<Health>();
  const runHealth = health.run;
  const checkHealth = useCallback(() => void runHealth(getHealth), [runHealth]);
  useEffect(() => {
    checkHealth();
  }, [checkHealth]);

  const go = (v: View) => {
    setView(v);
    setVisited((s) => new Set(s).add(v));
  };

  return (
    <div className="flex min-h-screen flex-col bg-canvas text-ink md:flex-row">
      <nav aria-label="Workspace" className="flex shrink-0 items-center gap-1 overflow-x-auto border-b border-line bg-panel px-2 py-2 md:sticky md:top-0 md:h-screen md:w-56 md:flex-col md:items-stretch md:border-b-0 md:border-r md:px-3 md:py-5">
        <div className="mr-2 hidden items-center gap-2 px-2 pb-6 md:flex">
          <Activity className="h-5 w-5 text-accent" aria-hidden />
          <span className="font-semibold tracking-tight">HawkEye-git</span>
        </div>
        {NAV.map(({ id, label, short, Icon }) => (
          <button
            key={id}
            type="button"
            onClick={() => go(id)}
            aria-current={view === id ? "page" : undefined}
            aria-label={label}
            className={`inline-flex shrink-0 items-center gap-2 rounded-md px-3 py-2 text-sm ${view === id ? "bg-raised text-ink" : "text-muted hover:text-ink"}`}
          >
            <Icon className={`h-4 w-4 ${view === id ? "text-accent" : ""}`} aria-hidden />
            <span className="sm:hidden">{short}</span>
            <span className="hidden sm:inline">{label}</span>
          </button>
        ))}
        <p className="mt-auto hidden px-3 text-[11px] leading-relaxed text-muted md:block">Advisory and read-only. HawkEye never writes to GitHub.</p>
      </nav>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-3 md:px-8">
          <div className="flex min-w-0 items-center gap-3">
            <h1 className="text-base font-semibold tracking-tight">HawkEye-git</h1>
            <span className="hidden text-xs text-muted sm:inline">Maintainer workspace</span>
            <span className="inline-flex items-center gap-1 truncate rounded border border-line px-2 py-0.5 font-mono text-xs text-muted" title="Active repository">
              <Github className="h-3 w-3" aria-hidden /> {repoContext}
            </span>
          </div>
          <HealthPill health={health} onRetry={checkHealth} />
        </header>
        <main className="flex-1 px-4 py-6 md:px-8">
          {visited.has("analyzer") && (
            <div hidden={view !== "analyzer"}>
              <Analyzer onRepoChange={setRepoContext} />
            </div>
          )}
          {visited.has("queue") && (
            <div hidden={view !== "queue"}>
              <Queue onRepoChange={setRepoContext} />
            </div>
          )}
          {visited.has("evidence") && (
            <div hidden={view !== "evidence"}>
              <Evidence />
            </div>
          )}
        </main>
      </div>
    </div>
  );
}
