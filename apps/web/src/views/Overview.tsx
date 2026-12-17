import { CircleCheck, CircleX, Clock, ExternalLink, GitPullRequestArrow, ListChecks, TriangleAlert } from "lucide-react";
import { useEffect } from "react";
import { getDashboardSummary } from "../api";
import { RequestStatus } from "../components/RequestStatus";
import { Card, Pill, fmt } from "../components/ui";
import { eventLabel } from "../labels";
import type { DashboardSummary } from "../types";
import { useSingleFlight } from "../useSingleFlight";

const CATEGORY_ORDER = ["Bug", "Feature Request", "Documentation", "Question/Support", "withheld"];
const PRIORITY_ORDER = ["critical", "high", "medium", "low", "unknown"];

export function Overview({ onOpenApprovals, onOpenActivity }: { onOpenApprovals: () => void; onOpenActivity: () => void }) {
  const summary = useSingleFlight<DashboardSummary>();
  const run = summary.run;
  useEffect(() => {
    void run(getDashboardSummary);
  }, [run]);

  const data = summary.data;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold">Overview</h2>
          <p className="text-sm text-muted">Every number below is computed from the approval database, not hard-coded.</p>
        </div>
        <button type="button" onClick={() => void run(getDashboardSummary)} className="rounded-md border border-line bg-panel px-3 py-1.5 text-xs text-muted hover:border-accent/60 hover:text-ink">
          Refresh
        </button>
      </div>

      <RequestStatus loading={summary.loading} slow={summary.slow} error={summary.error} onRetry={() => void run(getDashboardSummary)} label="Loading dashboard" />

      {data && (
        <>
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4" data-testid="overview-totals">
            <Stat label="Issues analysed" value={data.totals.issues_analysed} sub={`${data.totals.triage_runs} triage runs · ${data.totals.issues} issues stored`} />
            <Stat label="Pending approvals" value={data.totals.pending_approvals} sub={`${data.totals.awaiting_execution} approved, awaiting execution`} tone={data.totals.pending_approvals > 0 ? "amber" : undefined} onClick={onOpenApprovals} />
            <Stat label="Successful GitHub actions" value={data.totals.successful_actions} sub={`${data.totals.failed_actions} failed · ${data.totals.skipped_actions} skipped`} tone="accent" />
            <Stat label="Critical or high priority" value={data.totals.critical_or_high_priority} sub="weighted heuristic recommendation" tone="red" />
          </div>

          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <Stat label="Needs human review" value={data.totals.needs_human_review} sub="withheld classification" />
            <Stat label="Incomplete issues" value={data.totals.incomplete_issues} sub="required fields missing" />
            <Stat label="Duplicate hints" value={data.totals.issues_with_duplicate_hint} sub="TF-IDF cosine candidates (unverified)" />
            <Stat label="Repositories" value={data.totals.repositories} sub={`${data.totals.proposals} proposals total`} />
          </div>

          <div className="grid gap-4 lg:grid-cols-2">
            <Card title="Category distribution" badge={<Pill title="Latest triage run per issue">latest run per issue</Pill>}>
              <Distribution data={data.category_distribution} order={CATEGORY_ORDER} testId="category-distribution" />
            </Card>
            <Card title="Priority distribution" badge={<Pill tone="amber">heuristic, not validated</Pill>}>
              <Distribution data={data.priority_distribution} order={PRIORITY_ORDER} testId="priority-distribution" />
            </Card>
          </div>

          <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]">
            <Card title="Proposal states">
              {Object.keys(data.proposal_states).length === 0 ? (
                <p className="text-sm text-muted">No proposals yet. Open an issue in a connected repository to create one.</p>
              ) : (
                <ul className="space-y-1.5 text-sm" data-testid="proposal-states">
                  {Object.entries(data.proposal_states)
                    .sort((a, b) => b[1] - a[1])
                    .map(([state, count]) => (
                      <li key={state} className="flex items-center justify-between gap-2">
                        <span className="text-muted">{state.replace(/_/g, " ")}</span>
                        <span className="font-mono">{count}</span>
                      </li>
                    ))}
                </ul>
              )}
              <p className="mt-3 text-xs text-muted">
                Model vers{Object.keys(data.model_versions).length === 1 ? "ion" : "ions"}:{" "}
                <span className="font-mono">{Object.entries(data.model_versions).map(([v, n]) => `${v} (${n})`).join(", ") || "—"}</span>
              </p>
            </Card>

            <Card title="Recent activity" badge={<button type="button" onClick={onOpenActivity} className="text-xs text-accent hover:underline">View all</button>}>
              {data.recent_activity.length === 0 ? (
                <p className="text-sm text-muted">Nothing recorded yet.</p>
              ) : (
                <ul className="space-y-2" data-testid="recent-activity">
                  {data.recent_activity.slice(0, 8).map((e) => (
                    <li key={e.id} className="flex items-start gap-2 text-sm">
                      <EventIcon type={e.event_type} />
                      <div className="min-w-0">
                        <p className="truncate">{e.summary}</p>
                        <p className="text-xs text-muted">
                          {eventLabel(e.event_type)} · {e.actor ?? "system"}
                          {e.repository && (
                            <>
                              {" "}
                              · <span className="font-mono">{e.repository} #{e.issue_number}</span>
                            </>
                          )}
                        </p>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          </div>
        </>
      )}
    </div>
  );
}

function Stat({ label, value, sub, tone, onClick }: { label: string; value: number; sub?: string; tone?: "accent" | "amber" | "red"; onClick?: () => void }) {
  const colour = tone === "accent" ? "text-accent" : tone === "amber" ? "text-amber-300" : tone === "red" ? "text-red-300" : "";
  const inner = (
    <>
      <p className="text-xs text-muted">{label}</p>
      <p className={`font-mono text-2xl ${colour}`}>{value}</p>
      {sub && <p className="text-[11px] text-muted">{sub}</p>}
    </>
  );
  return onClick ? (
    <button type="button" onClick={onClick} className="rounded-lg border border-line bg-panel p-4 text-left hover:border-accent/60">
      {inner}
    </button>
  ) : (
    <div className="rounded-lg border border-line bg-panel p-4">{inner}</div>
  );
}

function Distribution({ data, order, testId }: { data: Record<string, number>; order: string[]; testId: string }) {
  const keys = [...order.filter((k) => k in data), ...Object.keys(data).filter((k) => !order.includes(k))];
  const total = Object.values(data).reduce((a, b) => a + b, 0);
  if (total === 0) return <p className="text-sm text-muted">No analysed issues yet.</p>;
  return (
    <ul className="space-y-2" data-testid={testId}>
      {keys.map((key) => (
        <li key={key} className="grid grid-cols-[9rem_1fr_3rem] items-center gap-2 text-xs">
          <span className="truncate text-muted">{key === "withheld" ? "withheld (review)" : key}</span>
          <div className="h-2 rounded bg-raised">
            <div className="h-2 rounded bg-accent/70" style={{ width: `${(data[key] / total) * 100}%` }} />
          </div>
          <span className="text-right font-mono">{data[key]}</span>
        </li>
      ))}
    </ul>
  );
}

export function EventIcon({ type }: { type: string }) {
  if (type.startsWith("github.execution_failed") || type.includes("failed") || type.includes("rejected")) return <CircleX className="mt-0.5 h-4 w-4 shrink-0 text-red-300" aria-hidden />;
  if (type === "github.executed" || type === "approval.executed") return <CircleCheck className="mt-0.5 h-4 w-4 shrink-0 text-accent" aria-hidden />;
  if (type.startsWith("approval.")) return <ListChecks className="mt-0.5 h-4 w-4 shrink-0 text-sky-300" aria-hidden />;
  if (type.startsWith("webhook.")) return <GitPullRequestArrow className="mt-0.5 h-4 w-4 shrink-0 text-muted" aria-hidden />;
  if (type.startsWith("proposal.")) return <Clock className="mt-0.5 h-4 w-4 shrink-0 text-amber-300" aria-hidden />;
  return <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0 text-muted" aria-hidden />;
}

export function ExternalIssueLink({ url, text }: { url: string; text: string }) {
  return (
    <a href={url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 font-mono text-ink hover:text-accent">
      {text} <ExternalLink className="h-3 w-3" aria-hidden />
    </a>
  );
}

export const fmtScore = (v: number | null | undefined) => (v == null ? "—" : fmt(v, 1));
