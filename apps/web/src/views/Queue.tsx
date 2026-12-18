import { ExternalLink, RefreshCw, Search } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { getQueue } from "../api";
import { RequestStatus } from "../components/RequestStatus";
import { Card, EmptyState, PageHeader, Pill, URGENCY_TONE, fmt, tableCls, tableWrapCls, tdCls, thCls } from "../components/ui";
import { useMinWidth } from "../hooks/useMinWidth";
import { fieldLabel, reasonLabel, stateTone } from "../labels";
import type { QueueItemView, QueueResponse } from "../types";
import { useSingleFlight } from "../useSingleFlight";

const CATEGORY_FILTERS = ["all", "Bug", "Feature Request", "Documentation", "Question/Support", "withheld"];
const PRIORITY_FILTERS = ["all", "critical", "high", "medium", "low"];

/**
 * Triage Queue: issues that arrived through the webhook, scored by the same
 * calibrated model. Filters are applied server-side over the stored triage runs.
 */
export function Queue({ onOpenProposal }: { onOpenProposal?: (proposalId: number) => void }) {
  const queue = useSingleFlight<QueueResponse>();
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState("all");
  const [priority, setPriority] = useState("all");
  const [reviewOnly, setReviewOnly] = useState(false);
  const [duplicatesOnly, setDuplicatesOnly] = useState(false);
  const [approval, setApproval] = useState("all");
  const [selected, setSelected] = useState<number | null>(null);
  const desktop = useMinWidth(768);

  const load = useCallback(
    (overrides?: Partial<{ search: string; category: string; priority: string; review: boolean; duplicates: boolean; approval: string }>) => {
      const q = { search, category, priority, review: reviewOnly, duplicates: duplicatesOnly, approval, ...overrides };
      void queue.run(() =>
        getQueue({
          search: q.search.trim() || undefined,
          category: q.category === "all" ? undefined : q.category,
          priority: q.priority === "all" ? undefined : q.priority,
          review: q.review ? true : undefined,
          duplicates: q.duplicates ? true : undefined,
          approval: q.approval === "all" ? undefined : q.approval,
          limit: 100,
        }),
      );
    },
    [queue, search, category, priority, reviewOnly, duplicatesOnly, approval],
  );

  useEffect(() => {
    load();
    // Re-run only when the filters change; `load` is rebuilt with them.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [category, priority, reviewOnly, duplicatesOnly, approval]);

  const items = useMemo(() => queue.data?.items ?? [], [queue.data]);
  const current = items.find((i) => i.issue.id === selected) ?? null;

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

  return (
    <div className="space-y-4">
      <PageHeader
        title="Triage Queue"
        description="Issues received through the GitHub webhook, scored by the calibrated model and stored with their approval state."
        actions={
          <button type="button" onClick={() => load()} className="inline-flex items-center gap-1.5 rounded-xl border border-line bg-panel/70 px-3 py-1.5 text-xs text-muted hover:border-accent/60 hover:text-ink">
            <RefreshCw className="h-3.5 w-3.5" aria-hidden /> Refresh
          </button>
        }
      />

      <form
        className="flex flex-wrap items-end gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          load();
        }}
      >
        <div>
          <label htmlFor="queue-search" className="mb-1 block text-xs text-muted">
            Search issues
          </label>
          <div className="flex items-center gap-2 rounded-xl border border-line bg-canvas/70 px-2">
            <Search className="h-3.5 w-3.5 text-muted" aria-hidden />
            <input
              id="queue-search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="title, repo#number or author"
              className="w-64 bg-transparent py-2 text-sm focus:outline-none"
            />
          </div>
        </div>
        <button type="submit" className="rounded-xl bg-accent px-3 py-2 text-sm font-medium text-canvas hover:bg-accent-strong">
          Search
        </button>
      </form>

      <div className="flex flex-wrap gap-2" aria-label="Category filters">
        {CATEGORY_FILTERS.map((c) => chip(category === c, c === "all" ? "All categories" : c === "withheld" ? "Withheld (review)" : c, () => setCategory(c)))}
      </div>
      <div className="flex flex-wrap gap-2" aria-label="Priority filters">
        {PRIORITY_FILTERS.map((p) => chip(priority === p, p === "all" ? "All priorities" : `${p} priority`, () => setPriority(p)))}
        {chip(reviewOnly, "Needs review", () => setReviewOnly(!reviewOnly))}
        {chip(duplicatesOnly, "Duplicate hints", () => setDuplicatesOnly(!duplicatesOnly))}
      </div>
      <div className="flex flex-wrap gap-2" aria-label="Approval filters">
        {["all", "PENDING", "APPROVED", "EXECUTED", "REJECTED", "EXPIRED", "none"].map((a) =>
          chip(approval === a, a === "all" ? "Any approval" : a === "none" ? "No proposal" : a.toLowerCase(), () => setApproval(a)),
        )}
      </div>

      <RequestStatus loading={queue.loading} slow={queue.slow} error={queue.error} onRetry={() => load()} label="Loading the triage queue" />

      {queue.data && items.length === 0 && (
        <EmptyState>
          {queue.data.total === 0 && !search && category === "all" && priority === "all" && !reviewOnly && !duplicatesOnly && approval === "all"
            ? "No issues have arrived through the webhook yet."
            : "No issues match these filters."}
        </EmptyState>
      )}

      {items.length > 0 && (
        <p className="text-xs text-muted">
          {queue.data?.total} issue{queue.data?.total === 1 ? "" : "s"} · sorted by the heuristic priority score
        </p>
      )}

      {items.length > 0 && (
        <div className="grid gap-4 xl:grid-cols-[minmax(0,1.15fr)_minmax(0,1fr)]">
          {desktop ? (
            <div className={tableWrapCls}>
              <table className={tableCls} aria-label="Issues">
                <thead>
                  <tr className="border-b border-line/70">
                    <th className={thCls}>Issue</th>
                    <th className={thCls}>Title</th>
                    <th className={thCls}>Category</th>
                    <th className={thCls}>Priority</th>
                    <th className={thCls}>Approval</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((item) => (
                    <tr key={`${item.issue.repository}#${item.issue.number}`} className={`border-b border-line/50 ${selected === item.issue.id ? "bg-raised/70" : "hover:bg-raised/40"}`}>
                      <td className={tdCls} colSpan={5}>
                        <button
                          type="button"
                          onClick={() => setSelected(item.issue.id)}
                          aria-current={selected === item.issue.id ? "true" : undefined}
                          className="grid w-full grid-cols-[9rem_minmax(0,1.4fr)_9rem_7rem_7rem] items-start gap-3 text-left"
                        >
                          <span className="font-mono text-xs text-muted">
                            {item.issue.repository}#{item.issue.number}
                          </span>
                          <span className="line-clamp-2 text-sm">{item.issue.title}</span>
                          <span>{item.triage.category ? <Pill tone="accent">{item.triage.category}</Pill> : <Pill tone="amber">Review · {item.triage.candidate_category}?</Pill>}</span>
                          <span>{item.triage.priority_level ? <Pill tone={URGENCY_TONE[item.triage.priority_level] ?? "neutral"}>{item.triage.priority_level} priority</Pill> : "—"}</span>
                          <span className="flex flex-wrap gap-1">
                            {item.approval.state && <Pill tone={stateTone(item.approval.state)}>{item.approval.state.replace(/_/g, " ")}</Pill>}
                            {!item.triage.complete && <Pill tone="red">missing info</Pill>}
                            {item.triage.duplicate_count > 0 && <Pill title="TF-IDF cosine candidates, unverified">dup hint</Pill>}
                            {item.triage.warnings.includes("documentation_domain_shift") && <Pill tone="amber">domain shift</Pill>}
                          </span>
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <ul className="space-y-2" aria-label="Issues">
              {items.map((item) => (
                <li key={`${item.issue.repository}#${item.issue.number}`}>
                  <button
                    type="button"
                    onClick={() => setSelected(item.issue.id)}
                    aria-current={selected === item.issue.id ? "true" : undefined}
                    className={`w-full rounded-2xl border p-3 text-left ${selected === item.issue.id ? "border-accent/60 bg-raised/80" : "border-line/80 bg-panel/70 hover:border-muted/50"}`}
                  >
                    <div className="flex items-center justify-between gap-2 text-xs text-muted">
                      <span className="font-mono">
                        {item.issue.repository}#{item.issue.number}
                      </span>
                      {item.approval.state && <Pill tone={stateTone(item.approval.state)}>{item.approval.state.replace(/_/g, " ")}</Pill>}
                    </div>
                    <p className="mt-1 line-clamp-2 text-sm">{item.issue.title}</p>
                    <div className="mt-2 flex flex-wrap gap-1.5">
                      {item.triage.category ? <Pill tone="accent">{item.triage.category}</Pill> : <Pill tone="amber">Review · {item.triage.candidate_category}?</Pill>}
                      {item.triage.priority_level && <Pill tone={URGENCY_TONE[item.triage.priority_level] ?? "neutral"}>{item.triage.priority_level} priority</Pill>}
                      {!item.triage.complete && <Pill tone="red">missing info</Pill>}
                      {item.triage.duplicate_count > 0 && <Pill title="TF-IDF cosine candidates, unverified">dup hint</Pill>}
                      {item.triage.warnings.includes("documentation_domain_shift") && <Pill tone="amber">domain shift</Pill>}
                    </div>
                  </button>
                </li>
              ))}
            </ul>
          )}
          <div className="min-w-0">
            {current ? <QueueDetail item={current} onOpenProposal={onOpenProposal} /> : <EmptyState>Select an issue to see its full triage breakdown.</EmptyState>}
          </div>
        </div>
      )}
    </div>
  );
}

export function QueueDetail({ item, onOpenProposal }: { item: QueueItemView; onOpenProposal?: (proposalId: number) => void }) {
  const t = item.triage;
  const classification = (t.analysis.classification ?? {}) as Record<string, unknown>;
  const explanation = (classification.explanation ?? {}) as { top_terms?: { term: string; weight: number }[]; summary?: string };
  const priority = (t.analysis.priority ?? {}) as Record<string, unknown>;
  const evidence = (priority.evidence ?? []) as { component: string; rule: string; match: string; points: number }[];
  const modelPrediction = {
    model_version: t.model_version,
    category: t.category,
    candidate_category: t.candidate_category,
    confidence: t.confidence,
    threshold: t.threshold,
    review_status: t.review_status,
    review_reasons: t.review_reasons,
    warnings: t.warnings,
    explanation: { method: "linear_term_contributions", top_terms: explanation.top_terms ?? [], summary: explanation.summary ?? "" },
  };

  return (
    <div className="space-y-4" data-testid="queue-detail">
      <Card
        title="Issue"
        badge={
          <a href={item.issue.html_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 font-mono text-xs hover:text-accent">
            open on GitHub <ExternalLink className="h-3 w-3" aria-hidden />
          </a>
        }
      >
        <p className="text-sm font-medium">{item.issue.title}</p>
        <p className="mt-1 text-xs text-muted">
          <span className="font-mono">
            {item.issue.repository}#{item.issue.number}
          </span>{" "}
          · {item.issue.state} · reported by {item.issue.author_login ?? "unknown"} · triaged {t.created_at?.replace("T", " ").slice(0, 19)}
        </p>
        {item.issue.labels.length > 0 && (
          <div className="mt-2 flex flex-wrap gap-1.5">
            {item.issue.labels.map((l) => (
              <Pill key={l}>{l}</Pill>
            ))}
          </div>
        )}
        {item.approval.proposal_id && (
          <div className="mt-3 flex flex-wrap items-center gap-2 text-xs">
            <span className="text-muted">
              Proposal #{item.approval.proposal_id}: <Pill tone={stateTone(item.approval.state)}>{item.approval.state?.replace(/_/g, " ")}</Pill> ·{" "}
              {item.approval.approved_count}/{item.approval.action_count} actions approved
            </span>
            {onOpenProposal && (
              <button type="button" onClick={() => onOpenProposal(item.approval.proposal_id!)} className="rounded-md border border-line bg-raised px-2.5 py-1 text-xs text-accent hover:border-accent/60">
                Open in Approvals
              </button>
            )}
          </div>
        )}
      </Card>

      <div className="grid gap-4 xl:grid-cols-2">
        <Card title="Classification" badge={<span className="font-mono text-[11px] text-muted">{t.model_version}</span>}>
          <div className="flex flex-wrap items-baseline gap-x-6 gap-y-2">
            <div>
              <p className="text-xs text-muted">Assigned category</p>
              <p className="text-xl font-semibold">{t.category ?? <span className="text-warn">Withheld</span>}</p>
            </div>
            <div>
              <p className="text-xs text-muted">Top candidate</p>
              <p className="text-base">{t.candidate_category}</p>
            </div>
            <div>
              <p className="text-xs text-muted">Confidence</p>
              <p className="font-mono text-base">
                {fmt(t.confidence, 4)} <span className="text-xs text-muted">/ threshold {fmt(t.threshold, 2)}</span>
              </p>
            </div>
          </div>
          {modelPrediction.review_reasons.length > 0 && (
            <ul className="mt-3 list-disc space-y-0.5 pl-4 text-xs text-warn/90">
              {modelPrediction.review_reasons.map((r) => (
                <li key={r}>{reasonLabel(r)}</li>
              ))}
            </ul>
          )}
          {(explanation.top_terms ?? []).length > 0 && (
            <>
              <p className="mt-4 text-xs text-muted">Top explanatory tokens</p>
              <ol className="mt-2 flex flex-wrap gap-1.5">
                {(explanation.top_terms ?? []).map((term) => (
                  <li key={term.term} className="rounded border border-line bg-raised px-2 py-0.5 font-mono text-xs">
                    {term.term} <span className="text-muted">+{fmt(term.weight, 3)}</span>
                  </li>
                ))}
              </ol>
            </>
          )}
          {explanation.summary && <p className="mt-3 text-xs leading-relaxed text-muted">{explanation.summary}</p>}
        </Card>

        <Card title="Priority recommendation" badge={<Pill tone={URGENCY_TONE[t.priority_level ?? "low"] ?? "neutral"}>{t.priority_level ?? "—"}</Pill>}>
          <p className="font-mono text-2xl">
            {t.priority_score != null ? fmt(t.priority_score, 1) : "—"}
            <span className="text-sm text-muted"> / 100</span>
          </p>
          {t.priority_explanation && <p className="mt-2 text-xs leading-relaxed text-muted">{t.priority_explanation}</p>}
          <p className="mt-2 text-xs text-muted">
            Urgency rules score {t.urgency_score ?? 0}/100 (feeds the 0.20 urgency weight). Weighted heuristic: not a trained model and not validated against priority labels.
          </p>
          {evidence.length > 0 && (
            <ul className="mt-3 space-y-1 text-xs">
              {evidence.slice(0, 8).map((e, i) => (
                <li key={`${e.rule}-${i}`} className="flex items-center justify-between gap-2">
                  <span className="text-muted">
                    {e.component}: {e.rule.replace(/_/g, " ")}
                  </span>
                  <span className="truncate font-mono text-accent" title={e.match}>
                    {e.match}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </Card>

        <Card title="Missing information" badge={<Pill tone={t.complete ? "accent" : "red"}>{t.complete ? "required fields present" : "required fields missing"}</Pill>}>
          {t.clarification_questions.length === 0 ? (
            <p className="text-sm text-muted">Nothing missing for the checked category.</p>
          ) : (
            <ul className="space-y-2 text-sm">
              {t.clarification_questions.map((q) => (
                <li key={q.field} className="rounded border border-line bg-raised p-2">
                  <p className="text-xs text-muted">
                    {fieldLabel(q.field)} <span className="text-[11px]">({q.severity})</span>
                  </p>
                  <p className="mt-0.5">{q.question}</p>
                </li>
              ))}
            </ul>
          )}
        </Card>

        <Card title="Duplicate candidates" badge={<Pill tone="amber">experimental · unverified</Pill>}>
          {t.duplicate_count === 0 || !t.top_duplicate ? (
            <p className="text-sm text-muted">No similar issues found by the TF-IDF index for this repository.</p>
          ) : (
            <ul className="space-y-1.5 text-sm">
              {(((t.analysis.duplicates as { candidates?: { repo: string; number: number; url: string; similarity: number }[] })?.candidates) ?? [])
                .slice(0, 3)
                .map((c) => (
                  <li key={c.number} className="flex items-center justify-between gap-2">
                    <a href={c.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 font-mono hover:text-accent">
                      {c.repo}#{c.number} <ExternalLink className="h-3 w-3" aria-hidden />
                    </a>
                    <span className="font-mono text-xs text-muted">cosine {fmt(c.similarity, 4)}</span>
                  </li>
                ))}
            </ul>
          )}
          <p className="mt-3 text-xs text-muted">Retrieval quality is unmeasured. HawkEye never marks or closes an issue as a duplicate.</p>
        </Card>
      </div>
    </div>
  );
}

export const isWithheld = (t: QueueItemView["triage"]) => t.category === null;
