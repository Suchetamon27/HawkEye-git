import { Database, Globe, RefreshCw } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { fetchDemoIssues, fetchRepoIssues } from "../api";
import { AnalysisOutput } from "../components/AnalysisOutput";
import { RequestStatus } from "../components/RequestStatus";
import { EmptyState, PageHeader, Pill, URGENCY_TONE, tableCls, tableWrapCls, tdCls, thCls } from "../components/ui";
import { useMinWidth } from "../hooks/useMinWidth";
import { CATEGORIES, type Category, type DemoIssuesResponse, type QueueItem, type RepoIssuesResponse } from "../types";
import { useSingleFlight } from "../useSingleFlight";
import { validateRepo } from "../validation";

export function DemoQueue({ onRepoChange }: { onRepoChange: (repo: string) => void }) {
  const [mode, setMode] = useState<"snapshot" | "live">("snapshot");
  const snap = useSingleFlight<DemoIssuesResponse>();
  const live = useSingleFlight<RepoIssuesResponse>();
  const [liveRepo, setLiveRepo] = useState("frappe/erpnext");
  const [repoError, setRepoError] = useState<string | null>(null);
  const [category, setCategory] = useState<Category | "all">("all");
  const [reviewOnly, setReviewOnly] = useState(false);
  const [selected, setSelected] = useState<number | null>(null);
  const desktop = useMinWidth(768);
  const runSnap = snap.run;

  const loadSnapshot = () => void runSnap(() => fetchDemoIssues());
  useEffect(() => {
    void runSnap(() => fetchDemoIssues());
  }, [runSnap]);

  const loadLive = () => {
    const err = validateRepo(liveRepo);
    setRepoError(err);
    if (err) return;
    const repo = liveRepo.trim().toLowerCase();
    setSelected(null);
    onRepoChange(repo);
    void live.run(() => fetchRepoIssues(repo, 25));
  };

  const active = mode === "snapshot" ? snap : live;
  const items: QueueItem[] = useMemo(() => active.data?.items ?? [], [active.data]);
  const counts = useMemo(() => {
    const byCat = Object.fromEntries(CATEGORIES.map((c) => [c, 0])) as Record<Category, number>;
    let review = 0;
    for (const i of items) {
      if (!i.triage) continue;
      byCat[i.triage.classification.candidate_category] += 1;
      if (i.triage.classification.review_status === "needs_human_review") review += 1;
    }
    return { byCat, review };
  }, [items]);
  const visible = items.filter(
    (i) => i.triage && (category === "all" || i.triage.classification.candidate_category === category) && (!reviewOnly || i.triage.classification.review_status === "needs_human_review"),
  );
  const current = items.find((i) => i.issue.number === selected) ?? null;

  const chip = (active: boolean, label: string, onClick: () => void) => (
    <button
      key={label}
      type="button"
      aria-pressed={active}
      onClick={onClick}
      className={`rounded-full border px-3 py-1 text-xs ${active ? "border-accent/60 bg-accent/10 text-accent" : "border-line bg-panel/70 text-muted hover:text-ink"}`}
    >
      {label}
    </button>
  );

  const issueButton = (i: QueueItem, compact: boolean) => {
    const c = i.triage!.classification;
    const isSel = i.issue.number === selected;
    return (
      <button
        type="button"
        onClick={() => setSelected(i.issue.number)}
        aria-current={isSel}
        className={`w-full text-left ${compact ? `rounded-2xl border p-3 ${isSel ? "border-accent/60 bg-raised/80" : "border-line/80 bg-panel/70 hover:border-muted/50"}` : ""}`}
      >
        <div className="flex items-center gap-2 text-xs text-muted">
          <span className="font-mono">#{i.issue.number}</span>
          {i.issue.phase1_split && <span>· Phase 1 {i.issue.phase1_split} split</span>}
        </div>
        <p className="mt-1 line-clamp-2 text-sm">{i.issue.title}</p>
        {compact && (
          <div className="mt-2 flex flex-wrap gap-1.5">
            {c.category ? <Pill tone="accent">{c.category}</Pill> : <Pill tone="amber">Review · {c.candidate_category}?</Pill>}
            <Pill tone={URGENCY_TONE[i.triage!.urgency.level]}>{i.triage!.urgency.level} urgency</Pill>
            {!i.triage!.missing_information.complete && <Pill tone="red">missing info</Pill>}
          </div>
        )}
      </button>
    );
  };

  return (
    <div className="space-y-4">
      <PageHeader
        title="Snapshot & Live Queue"
        description="Unchanged read-only workspace: the committed ERPNext snapshot or any public repository. Pills show the model's output, not GitHub labels."
        actions={
          <div role="tablist" className="glass-panel inline-flex rounded-xl p-1">
            {(
              [
                ["snapshot", "ERPNext snapshot", Database],
                ["live", "Live repository", Globe],
              ] as const
            ).map(([m, label, Icon]) => (
              <button
                key={m}
                type="button"
                role="tab"
                aria-selected={mode === m}
                onClick={() => {
                  setMode(m);
                  setSelected(null);
                  if (m === "snapshot") onRepoChange("frappe/erpnext");
                }}
                className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs ${mode === m ? "bg-raised text-ink" : "text-muted hover:text-ink"}`}
              >
                <Icon className="h-3.5 w-3.5" aria-hidden /> {label}
              </button>
            ))}
          </div>
        }
      />

      {mode === "snapshot" && snap.data?.snapshot && (
        <p className="text-xs text-muted">
          {snap.data.total} newest open <span className="font-mono">{snap.data.snapshot.repo}</span> issues, fetched{" "}
          <span className="font-mono">{snap.data.snapshot.fetched_at}</span>
          {snap.data.snapshot.total_open_at_fetch != null && <> (of {snap.data.snapshot.total_open_at_fetch} open at the time)</>}. Issues marked "Phase 1 … split" are also in the Phase 1 dataset.
        </p>
      )}
      {mode === "live" && (
        <form
          className="glass-panel flex flex-wrap items-start gap-2 rounded-2xl p-3"
          onSubmit={(e) => {
            e.preventDefault();
            loadLive();
          }}
        >
          <div>
            <label htmlFor="live-repo" className="sr-only">
              Public repository
            </label>
            <input id="live-repo" value={liveRepo} onChange={(e) => setLiveRepo(e.target.value)} className="w-64 rounded-xl border border-line bg-canvas/70 px-3 py-2 font-mono text-sm focus:border-accent/60 focus:outline-none" />
            {repoError && <p className="mt-1 text-xs text-danger">{repoError}</p>}
          </div>
          <button type="submit" disabled={live.loading} className="inline-flex items-center gap-1.5 rounded-xl bg-accent px-3 py-2 text-sm font-medium text-canvas hover:bg-accent-strong disabled:opacity-50">
            <RefreshCw className="h-4 w-4" aria-hidden /> Load 25 newest open issues
          </button>
          <p className="basis-full text-xs text-muted">One read-only GitHub Search call through the API server. Repositories outside the training corpus get a warning.</p>
        </form>
      )}

      <RequestStatus loading={active.loading} slow={active.slow} error={active.error} onRetry={mode === "snapshot" ? loadSnapshot : loadLive} label={mode === "snapshot" ? "Scoring snapshot issues" : "Fetching and scoring issues"} />

      {items.length > 0 && (
        <div className="flex flex-wrap gap-2" aria-label="Filters">
          {chip(category === "all", `All (${items.length})`, () => setCategory("all"))}
          {CATEGORIES.map((c) => chip(category === c, `${c} (${counts.byCat[c]})`, () => setCategory(c)))}
          {chip(reviewOnly, `Needs review (${counts.review})`, () => setReviewOnly(!reviewOnly))}
        </div>
      )}
      {mode === "live" && live.data && live.data.items.length === 0 && <p className="text-sm text-muted">No open issues found.</p>}

      {items.length > 0 && (
        <div className="grid gap-4 xl:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)]">
          {desktop ? (
            <div className={tableWrapCls}>
              <table className={tableCls} aria-label="Issues">
                <thead>
                  <tr className="border-b border-line/70">
                    <th className={thCls}>Issue</th>
                    <th className={thCls}>Title</th>
                    <th className={thCls}>Category</th>
                    <th className={thCls}>Urgency</th>
                  </tr>
                </thead>
                <tbody>
                  {visible.map((i) => {
                    const c = i.triage!.classification;
                    const isSel = i.issue.number === selected;
                    return (
                      <tr key={i.issue.number} className={`border-b border-line/50 ${isSel ? "bg-raised/70" : "hover:bg-raised/40"}`}>
                        <td className={tdCls} colSpan={4}>
                          <button type="button" onClick={() => setSelected(i.issue.number)} aria-current={isSel} className="grid w-full grid-cols-[5.5rem_minmax(0,1.4fr)_9rem_8rem] items-start gap-3 text-left">
                            <span className="font-mono text-xs text-muted">#{i.issue.number}</span>
                            <span className="line-clamp-2 text-sm">{i.issue.title}</span>
                            <span>{c.category ? <Pill tone="accent">{c.category}</Pill> : <Pill tone="amber">Review · {c.candidate_category}?</Pill>}</span>
                            <span className="flex flex-wrap gap-1">
                              <Pill tone={URGENCY_TONE[i.triage!.urgency.level]}>{i.triage!.urgency.level} urgency</Pill>
                              {!i.triage!.missing_information.complete && <Pill tone="red">missing info</Pill>}
                            </span>
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                  {visible.length === 0 && (
                    <tr>
                      <td className={`${tdCls} text-sm text-muted`} colSpan={4}>
                        No issues match these filters.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          ) : (
            <ul className="max-h-[70vh] space-y-2 overflow-y-auto pr-1" aria-label="Issues">
              {visible.map((i) => (
                <li key={i.issue.number}>{issueButton(i, true)}</li>
              ))}
              {visible.length === 0 && <li className="text-sm text-muted">No issues match these filters.</li>}
            </ul>
          )}
          <div className="min-w-0">
            {current?.triage ? <AnalysisOutput result={current.triage} issue={current.issue} /> : <EmptyState>Select an issue to see its full triage breakdown.</EmptyState>}
          </div>
        </div>
      )}
    </div>
  );
}
