import { AlertTriangle, Check, Clock, ExternalLink, MessageSquare, PenLine, Play, RotateCcw, ShieldAlert, ShieldCheck, Tag, Trash2, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  approveActions,
  editAction,
  executeProposal,
  getApproval,
  getApprovals,
  rejectProposal,
  removeAction,
  revokeProposal,
  sendFeedback,
} from "../api";
import { RequestStatus } from "../components/RequestStatus";
import { Card, EmptyState, PageHeader, Pill, fmt, tableCls, tableWrapCls, tdCls, thCls } from "../components/ui";
import { useMinWidth } from "../hooks/useMinWidth";
import { actionKindLabel, purposeLabel, reasonLabel, stateTone, warningLabel } from "../labels";
import type { ApprovalDetail, ApprovalsResponse, ProposedAction } from "../types";
import { useSingleFlight } from "../useSingleFlight";

const STATE_FILTERS = ["PENDING", "APPROVED", "EXECUTED", "FAILED", "PARTIALLY_EXECUTED", "REJECTED", "EXPIRED", "REVOKED"];

interface Props {
  csrf: string | null;
  onExecuted?: () => void;
  /** Deep link from the Triage Queue: preselect this proposal. */
  initialProposalId?: number | null;
}

export function Approvals({ csrf, onExecuted, initialProposalId }: Props) {
  const list = useSingleFlight<ApprovalsResponse>();
  const [stateFilter, setStateFilter] = useState<string>("PENDING");
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const desktop = useMinWidth(768);
  const runList = list.run;

  const load = useCallback(() => {
    void runList(() => getApprovals(stateFilter === "ALL" ? undefined : stateFilter));
  }, [runList, stateFilter]);

  useEffect(() => {
    load();
  }, [load]);

  const items = list.data?.items ?? [];
  const current = items.find((i) => i.id === selectedId) ?? null;

  useEffect(() => {
    if (initialProposalId == null) return;
    if (items.some((i) => i.id === initialProposalId)) {
      setSelectedId(initialProposalId);
    } else if (stateFilter !== "ALL") {
      setStateFilter("ALL"); // the proposal may be in another state
    }
  }, [initialProposalId, items, stateFilter]);

  return (
    <div className="space-y-4">
      <PageHeader
        title="Approvals"
        description="HawkEye never writes to GitHub on its own. Choose exactly which proposed actions to approve, then execute them."
        actions={
          <button type="button" onClick={load} className="inline-flex items-center gap-1.5 rounded-xl border border-line bg-panel/70 px-3 py-1.5 text-xs text-muted hover:border-accent/60 hover:text-ink">
            <RotateCcw className="h-3.5 w-3.5" aria-hidden /> Refresh
          </button>
        }
      />

      <div className="flex flex-wrap gap-2" aria-label="Filter by proposal state">
        {["ALL", ...STATE_FILTERS].map((s) => {
          const count = s === "ALL" ? undefined : list.data?.counts?.[s];
          return (
            <button
              key={s}
              type="button"
              aria-pressed={stateFilter === s}
              onClick={() => {
                setStateFilter(s);
                setSelectedId(null);
              }}
              className={`rounded-full border px-3 py-1 text-xs ${stateFilter === s ? "border-accent/60 bg-accent/10 text-accent" : "border-line bg-panel/70 text-muted hover:text-ink"}`}
            >
              {s === "ALL" ? "All" : s.replace(/_/g, " ")}
              {count !== undefined ? ` (${count})` : ""}
            </button>
          );
        })}
      </div>

      <RequestStatus loading={list.loading} slow={list.slow} error={list.error} onRetry={load} label="Loading proposals" />

      {!list.loading && !list.error && items.length === 0 && (
        <EmptyState>
          No proposals in this state. Proposals are created when an <span className="font-mono">issues</span> webhook is processed.
        </EmptyState>
      )}

      {items.length > 0 && (
        <div className="grid gap-4 xl:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)]">
          {desktop ? (
            <div className={tableWrapCls}>
              <table className={tableCls} aria-label="Proposals">
                <thead>
                  <tr className="border-b border-line/70">
                    <th className={thCls}>Issue</th>
                    <th className={thCls}>Title</th>
                    <th className={thCls}>Prediction</th>
                    <th className={thCls}>State</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((p) => (
                    <tr key={p.id} className={`border-b border-line/50 ${selectedId === p.id ? "bg-raised/70" : "hover:bg-raised/40"}`}>
                      <td className={tdCls} colSpan={4}>
                        <button
                          type="button"
                          onClick={() => setSelectedId(p.id)}
                          aria-current={selectedId === p.id ? "true" : undefined}
                          className="grid w-full grid-cols-[9rem_minmax(0,1.4fr)_10rem_7rem] items-start gap-3 text-left"
                        >
                          <span className="font-mono text-xs text-muted">
                            {p.issue.repository}#{p.issue.number}
                          </span>
                          <span className="min-w-0">
                            <span className="line-clamp-2 text-sm">{p.issue.title}</span>
                            <span className="mt-1 block text-[11px] text-muted">
                              {p.actions.length} proposed · {p.prediction.candidate_category} ({fmt(p.prediction.confidence, 3)}) · {p.prediction.priority_level ?? "—"} priority
                            </span>
                          </span>
                          <span className="text-xs text-muted">{p.prediction.candidate_category}</span>
                          <Pill tone={stateTone(p.state)}>{p.state.replace(/_/g, " ")}</Pill>
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <ul className="space-y-2" aria-label="Proposals">
              {items.map((p) => (
                <li key={p.id}>
                  <button
                    type="button"
                    onClick={() => setSelectedId(p.id)}
                    aria-current={selectedId === p.id ? "true" : undefined}
                    className={`w-full rounded-2xl border p-3 text-left ${selectedId === p.id ? "border-accent/60 bg-raised/80" : "border-line/80 bg-panel/70 hover:border-muted/50"}`}
                  >
                    <div className="flex items-center justify-between gap-2 text-xs text-muted">
                      <span className="font-mono">
                        {p.issue.repository}#{p.issue.number}
                      </span>
                      <Pill tone={stateTone(p.state)}>{p.state.replace(/_/g, " ")}</Pill>
                    </div>
                    <p className="mt-1 line-clamp-2 text-sm">{p.issue.title}</p>
                    <p className="mt-1 text-[11px] text-muted">
                      {p.actions.length} proposed · {p.prediction.candidate_category} ({fmt(p.prediction.confidence, 3)}) · {p.prediction.priority_level ?? "—"} priority
                    </p>
                  </button>
                </li>
              ))}
            </ul>
          )}
          <div className="min-w-0">
            {current ? (
              <ApprovalDetailPanel key={current.id} initial={current} csrf={csrf} onChanged={load} onExecuted={onExecuted} />
            ) : (
              <EmptyState>Select a proposal to review its prediction and actions.</EmptyState>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

interface DetailProps {
  initial: ApprovalDetail;
  csrf: string | null;
  onChanged: () => void;
  onExecuted?: () => void;
}

export function ApprovalDetailPanel({ initial, csrf, onChanged, onExecuted }: DetailProps) {
  const [detail, setDetail] = useState<ApprovalDetail>(initial);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [outcome, setOutcome] = useState<string | null>(null);
  const [editing, setEditing] = useState<number | null>(null);
  const [draft, setDraft] = useState("");

  // The parent list is refetched after every mutation. Only adopt the list's copy when it
  // is a *different* proposal or strictly newer, otherwise a background refresh would wipe
  // the execution result (which only the execute response carries).
  const latest = useRef(detail);
  latest.current = detail;
  useEffect(() => {
    const prev = latest.current;
    const newer = (initial.updated_at ?? "") > (prev.updated_at ?? "");
    if (initial.id === prev.id && !newer) return;
    setDetail(initial);
    setSelected(new Set());
    setOutcome(null);
    setError(null);
  }, [initial]);

  const state = detail.state;
  const pending = state === "PENDING";
  const executable = state === "APPROVED" || state === "FAILED" || state === "PARTIALLY_EXECUTED";
  const canApprove = pending && selected.size > 0 && !!csrf;
  const approvedCount = detail.actions.filter((a) => a.approved).length;

  const call = async (label: string, fn: () => Promise<ApprovalDetail>, after?: () => void) => {
    if (!csrf) {
      setError("Your session has no CSRF token. Reload and sign in again.");
      return;
    }
    setBusy(label);
    setError(null);
    try {
      const updated = await fn();
      setDetail(updated);
      after?.();
      onChanged();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  };

  const toggle = (id: number) =>
    setSelected((s) => {
      const next = new Set(s);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  const runExecute = () =>
    call("execute", () => executeProposal(detail.id, csrf!), () => {
      onExecuted?.();
      setOutcome("Execution finished — see the result below and the Activity page.");
    });

  return (
    <div className="space-y-4" data-testid="approval-detail">
      <Card
        title="Proposal"
        badge={
          <span className="flex items-center gap-2">
            <Pill tone={stateTone(state)}>{state.replace(/_/g, " ")}</Pill>
            <span className="font-mono text-[11px] text-muted">#{detail.id}</span>
          </span>
        }
      >
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <a href={detail.issue.html_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 font-mono hover:text-accent">
            {detail.issue.repository}#{detail.issue.number} <ExternalLink className="h-3 w-3" aria-hidden />
          </a>
          <span className="text-muted">·</span>
          <span>{detail.issue.title}</span>
        </div>
        <dl className="mt-3 grid gap-2 text-xs sm:grid-cols-2 lg:grid-cols-3">
          <Meta label="Proposed" value={detail.created_at ?? "—"} />
          <Meta label="Expires" value={detail.expires_at} />
          <Meta label="Decided by" value={detail.decided_by ?? "—"} />
          <Meta label="Model version" value={detail.prediction.model_version} />
          <Meta label="Current GitHub labels" value={detail.issue.labels.length ? detail.issue.labels.join(", ") : "none"} />
          <Meta label="Reviewed snapshot" value={`updated_at ${detail.issue.github_updated_at ?? "unknown"}`} />
        </dl>
        {detail.decision_note && <p className="mt-2 text-xs text-muted">Decision note: {detail.decision_note}</p>}
        {(state === "EXPIRED" || state === "REVOKED" || state === "REJECTED") && (
          <p className="mt-3 flex items-start gap-2 rounded border border-line bg-raised p-2 text-xs text-muted">
            <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-amber-300" aria-hidden />
            {state === "EXPIRED"
              ? "This proposal expired, so it can no longer be executed. Re-run triage on the issue to create a fresh proposal."
              : state === "REVOKED"
                ? "The approval was revoked. Nothing can be executed from this proposal."
                : "This proposal was rejected. Rejected proposals are never executable."}
          </p>
        )}
      </Card>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Model prediction" badge={<span className="font-mono text-[11px] text-muted">{detail.prediction.model_version}</span>}>
          <div className="flex flex-wrap gap-x-6 gap-y-2">
            <div>
              <p className="text-xs text-muted">Assigned category</p>
              <p className="text-base font-semibold">{detail.prediction.category ?? <span className="text-warn">Withheld</span>}</p>
            </div>
            <div>
              <p className="text-xs text-muted">Top candidate</p>
              <p className="text-base">{detail.prediction.candidate_category}</p>
            </div>
            <div>
              <p className="text-xs text-muted">Confidence</p>
              <p className="font-mono text-base">
                {fmt(detail.prediction.confidence, 4)} <span className="text-xs text-muted">/ {fmt(detail.prediction.threshold, 2)}</span>
              </p>
            </div>
          </div>
          {detail.prediction.review_reasons.length > 0 && (
            <ul className="mt-2 list-disc space-y-0.5 pl-4 text-xs text-warn/90">
              {detail.prediction.review_reasons.map((r) => (
                <li key={r}>{reasonLabel(r)}</li>
              ))}
            </ul>
          )}
          <p className="mt-3 text-xs text-muted">
            Priority recommendation: <span className="text-ink">{detail.prediction.priority_level ?? "—"}</span> ({detail.prediction.priority_score ?? "—"}/100, weighted heuristic) · completeness{" "}
            {detail.prediction.completeness_complete ? "ok" : "incomplete"}
          </p>
        </Card>

        <Card title="Duplicate candidates" badge={<Pill tone="amber">unverified</Pill>}>
          {detail.prediction.duplicate_candidates.length === 0 ? (
            <p className="text-sm text-muted">No similar issues found by the TF-IDF index.</p>
          ) : (
            <ul className="space-y-1.5 text-sm">
              {detail.prediction.duplicate_candidates.slice(0, 3).map((c) => (
                <li key={c.number} className="flex items-center justify-between gap-2">
                  <a href={c.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 font-mono hover:text-accent">
                    {c.repo}#{c.number} <ExternalLink className="h-3 w-3" aria-hidden />
                  </a>
                  <span className="font-mono text-xs text-muted">cosine {fmt(c.similarity, 4)}</span>
                </li>
              ))}
            </ul>
          )}
          <p className="mt-3 text-xs text-muted">HawkEye never closes or marks an issue as a duplicate. Confirm any relationship yourself.</p>
        </Card>
      </div>

      <Card
        title="Proposed actions"
        badge={
          pending ? (
            <span className="text-[11px] text-muted">select the actions to approve</span>
          ) : (
            <span className="text-[11px] text-muted">{approvedCount} approved</span>
          )
        }
      >
        <ul className="space-y-3" data-testid="proposed-actions">
          {detail.actions.map((action) => (
            <ActionRow
              key={action.id}
              action={action}
              selectable={pending}
              selected={selected.has(action.id)}
              onToggle={() => toggle(action.id)}
              editable={pending && !!csrf}
              editing={editing === action.id}
              draft={draft}
              onDraft={setDraft}
              onStartEdit={() => {
                setEditing(action.id);
                setDraft(action.payload.body ?? action.payload.label ?? "");
              }}
              onCancelEdit={() => setEditing(null)}
              onSaveEdit={() =>
                call("edit", () =>
                  editAction(
                    detail.id,
                    action.id,
                    action.kind === "add_label" ? { label: draft } : { body: draft },
                    csrf!,
                  ),
                ).then(() => setEditing(null))
              }
              onRemove={() => call("remove", () => removeAction(detail.id, action.id, csrf!))}
            />
          ))}
        </ul>

        {pending && (
          <div className="mt-4 space-y-3 border-t border-line pt-3">
            <label className="block text-xs text-muted" htmlFor="decision-note">
              Optional note for the audit trail
            </label>
            <input id="decision-note" value={note} onChange={(e) => setNote(e.target.value)} className="w-full rounded-xl border border-line bg-canvas/70 px-3 py-2 text-sm focus:border-accent/60 focus:outline-none" />
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                disabled={!canApprove || busy !== null}
                onClick={() =>
                  call("approve", () => approveActions(detail.id, [...selected], note || null, csrf!), () => {
                    setSelected(new Set());
                    setOutcome("Approved. Execute the approved actions when you are ready.");
                  })
                }
                className="inline-flex items-center gap-1.5 rounded-xl bg-accent px-3 py-2 text-sm font-medium text-canvas hover:bg-accent-strong disabled:opacity-50"
              >
                <Check className="h-4 w-4" aria-hidden /> Approve {selected.size} selected
              </button>
              <button
                type="button"
                disabled={busy !== null}
                onClick={() => call("reject", () => rejectProposal(detail.id, note || null, csrf!), () => setOutcome("Rejected. This proposal can never be executed."))}
                className="inline-flex items-center gap-1.5 rounded-xl border border-danger/50 bg-danger/10 px-3 py-2 text-sm text-danger hover:border-danger disabled:opacity-50"
              >
                <X className="h-4 w-4" aria-hidden /> Reject proposal
              </button>
              <p className="text-xs text-muted">
                {approvedCount > 0 && !pending ? "" : "Approve only what you have checked; nothing is written to GitHub until you execute."}
              </p>
            </div>
          </div>
        )}

        {executable && (
          <div className="mt-4 space-y-3 border-t border-line pt-3">
            <p className="text-sm">
              {approvedCount} action{approvedCount === 1 ? "" : "s"} approved. HawkEye will re-read the issue from GitHub and check it has not changed since it was reviewed before writing anything.
            </p>
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                disabled={busy !== null || !csrf}
                onClick={runExecute}
                className="inline-flex items-center gap-1.5 rounded-xl bg-accent px-3 py-2 text-sm font-medium text-canvas hover:bg-accent-strong disabled:opacity-50"
              >
                <Play className="h-4 w-4" aria-hidden /> Execute approved actions
              </button>
              <button
                type="button"
                disabled={busy !== null || !csrf}
                onClick={() => call("revoke", () => revokeProposal(detail.id, note || null, csrf!), () => setOutcome("Approval revoked."))}
                className="inline-flex items-center gap-1.5 rounded-xl border border-line bg-raised px-3 py-2 text-sm text-muted hover:text-ink disabled:opacity-50"
              >
                Revoke approval
              </button>
            </div>
          </div>
        )}

        {state === "APPROVED" && approvedCount === 0 && <p className="mt-3 text-xs text-warn">No action is marked approved on this proposal.</p>}
      </Card>

      {busy && (
        <p role="status" className="text-xs text-muted">
          Working: {busy}…
        </p>
      )}
      {error && (
        <div role="alert" className="rounded-2xl border border-danger/40 bg-danger/10 p-3 text-sm text-danger">
          {error}
        </div>
      )}
      {outcome && !error && (
        <div role="status" className="rounded-2xl border border-accent/40 bg-accent/5 p-3 text-sm text-accent">
          {outcome}
        </div>
      )}
      {detail.execution && <ExecutionResult execution={detail.execution} />}

      <FeedbackCard detail={detail} csrf={csrf} onRecorded={() => onChanged()} />

      {detail.history && detail.history.length > 0 && (
        <Card title="Audit history">
          <ul className="space-y-1.5 text-xs">
            {detail.history.map((e) => (
              <li key={e.id} className="flex flex-wrap items-baseline gap-2">
                <span className="font-mono text-muted">{e.at?.replace("T", " ").slice(0, 19)}</span>
                <span className="text-ink">{e.event_type}</span>
                <span className="text-muted">by {e.actor ?? "system"}</span>
              </li>
            ))}
          </ul>
        </Card>
      )}
    </div>
  );
}

function Meta({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt className="text-muted">{label}</dt>
      <dd className="break-words font-mono">{value}</dd>
    </div>
  );
}

interface ActionRowProps {
  action: ProposedAction;
  selectable: boolean;
  selected: boolean;
  onToggle: () => void;
  editable: boolean;
  editing: boolean;
  draft: string;
  onDraft: (v: string) => void;
  onStartEdit: () => void;
  onCancelEdit: () => void;
  onSaveEdit: () => void;
  onRemove: () => void;
}

function ActionRow({ action, selectable, selected, onToggle, editable, editing, draft, onDraft, onStartEdit, onCancelEdit, onSaveEdit, onRemove }: ActionRowProps) {
  const Icon = action.kind === "add_label" ? Tag : MessageSquare;
  const exec = action.execution;
  return (
    <li className="glass-raised rounded-2xl p-3" data-testid={`action-${action.id}`}>
      <div className="flex items-start gap-3">
        {selectable ? (
          <input
            type="checkbox"
            id={`action-check-${action.id}`}
            checked={selected}
            onChange={onToggle}
            aria-label={`Select ${actionKindLabel(action.kind)}: ${action.payload.label ?? purposeLabel(action.payload.purpose)}`}
            className="mt-1 h-4 w-4 accent-[var(--color-accent)]"
          />
        ) : (
          <span className="mt-1 inline-flex h-4 w-4 items-center justify-center">
            {action.approved ? <Check className="h-4 w-4 text-accent" aria-hidden /> : <X className="h-4 w-4 text-muted" aria-hidden />}
          </span>
        )}
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <Icon className="h-3.5 w-3.5 text-muted" aria-hidden />
            <span className="text-sm font-medium">{actionKindLabel(action.kind)}</span>
            <Pill>{purposeLabel(action.payload.purpose)}</Pill>
            {action.approved && <Pill tone="accent">approved</Pill>}
            {exec && <Pill tone={exec.status === "executed" ? "accent" : exec.status === "failed" ? "red" : "neutral"}>{exec.status.replace(/_/g, " ")}</Pill>}
          </div>
          {action.kind === "add_label" ? (
            <p className="mt-2 font-mono text-sm">{action.payload.label}</p>
          ) : editing ? (
            <div className="mt-2 space-y-2">
              <textarea aria-label="Edit comment" value={draft} onChange={(e) => onDraft(e.target.value)} rows={8} className="w-full rounded-md border border-line bg-canvas px-3 py-2 font-mono text-xs focus:border-accent/60 focus:outline-none" />
              <div className="flex gap-2">
                <button type="button" onClick={onSaveEdit} className="rounded-md bg-accent px-2.5 py-1 text-xs font-medium text-canvas hover:bg-accent-strong">
                  Save
                </button>
                <button type="button" onClick={onCancelEdit} className="rounded-md border border-line px-2.5 py-1 text-xs text-muted hover:text-ink">
                  Cancel
                </button>
              </div>
            </div>
          ) : (
            <pre className="mt-2 max-h-48 overflow-auto whitespace-pre-wrap rounded border border-line bg-canvas p-2 font-mono text-[11px] leading-relaxed text-ink/90">{action.payload.body}</pre>
          )}
          <p className="mt-2 text-xs text-muted">{action.rationale}</p>
          {editable && !editing && (
            <div className="mt-2 flex gap-2">
              <button type="button" onClick={onStartEdit} className="inline-flex items-center gap-1 rounded border border-line px-2 py-0.5 text-[11px] text-muted hover:text-ink">
                <PenLine className="h-3 w-3" aria-hidden /> Edit
              </button>
              <button type="button" onClick={onRemove} className="inline-flex items-center gap-1 rounded border border-line px-2 py-0.5 text-[11px] text-muted hover:text-danger">
                <Trash2 className="h-3 w-3" aria-hidden /> Remove
              </button>
            </div>
          )}
          {exec && (
            <dl className="mt-2 space-y-0.5 text-[11px] text-muted">
              <div>
                <dt className="inline">Execution: </dt>
                <dd className="inline font-mono">
                  {exec.status} · HTTP {exec.response_status ?? "—"} · attempt {exec.attempt} · by {exec.executed_by}
                </dd>
              </div>
              {exec.error && (
                <div className="text-danger">
                  <dt className="inline">Error: </dt>
                  <dd className="inline">{exec.error}</dd>
                </div>
              )}
              {exec.github_object_url && (
                <div>
                  <a href={exec.github_object_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-accent hover:underline">
                    GitHub object <ExternalLink className="h-3 w-3" aria-hidden />
                  </a>
                </div>
              )}
            </dl>
          )}
        </div>
      </div>
    </li>
  );
}

export function ExecutionResult({ execution }: { execution: NonNullable<ApprovalDetail["execution"]> }) {
  return (
    <Card title="Execution result" badge={<Pill tone={execution.proposal_state === "EXECUTED" ? "accent" : execution.proposal_state === "FAILED" ? "red" : "amber"}>{execution.proposal_state.replace(/_/g, " ")}</Pill>}>
      {execution.error && (
        <p role="alert" className="mb-3 flex items-start gap-2 rounded-xl border border-warn/40 bg-warn/10 p-2 text-xs text-warn">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
          {execution.error}
        </p>
      )}
      <ul className="space-y-1.5 text-xs" data-testid="execution-result">
        {execution.executed.map((e) => (
          <li key={`x-${e.action_id}`} className="flex items-center gap-2 text-accent">
            <ShieldCheck className="h-3.5 w-3.5" aria-hidden /> {e.kind} {e.kind === "add_label" ? `"${String(e.payload.label)}"` : "comment"} applied to GitHub
          </li>
        ))}
        {execution.failed.map((e) => (
          <li key={`f-${e.action_id}`} className="flex items-center gap-2 text-danger">
            <AlertTriangle className="h-3.5 w-3.5" aria-hidden /> {e.kind} failed: {e.error}
          </li>
        ))}
        {execution.skipped.map((e, i) => (
          <li key={`s-${i}`} className="flex items-center gap-2 text-muted">
            <Clock className="h-3.5 w-3.5" aria-hidden /> skipped: {e.reason.replace(/_/g, " ")}
          </li>
        ))}
      </ul>
    </Card>
  );
}

function FeedbackCard({ detail, csrf, onRecorded }: { detail: ApprovalDetail; csrf: string | null; onRecorded: () => void }) {
  const [field, setField] = useState("category_correction");
  const [corrected, setCorrected] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  if (!csrf) return null;
  const submit = async () => {
    setBusy(true);
    setDone(false);
    try {
      await sendFeedback(detail.id, { field, corrected: corrected || null, predicted: detail.prediction.candidate_category, note: null }, csrf);
      setDone(true);
      setCorrected("");
      onRecorded();
    } finally {
      setBusy(false);
    }
  };
  return (
    <Card title="Maintainer feedback" badge={<span className="text-[11px] text-muted">collected for later evaluation</span>}>
      <div className="flex flex-wrap items-end gap-2">
        <div>
          <label htmlFor="feedback-field" className="mb-1 block text-xs text-muted">
            What are you correcting?
          </label>
          <select id="feedback-field" value={field} onChange={(e) => setField(e.target.value)} className="rounded-md border border-line bg-canvas px-2 py-1.5 text-sm">
            <option value="category_correction">Category</option>
            <option value="priority_override">Priority</option>
            <option value="duplicate_confirmation">Duplicate match</option>
          </select>
        </div>
        <div>
          <label htmlFor="feedback-value" className="mb-1 block text-xs text-muted">
            Correct value
          </label>
          <input id="feedback-value" value={corrected} onChange={(e) => setCorrected(e.target.value)} placeholder="e.g. Feature Request" className="w-56 rounded-md border border-line bg-canvas px-3 py-1.5 text-sm focus:border-accent/60 focus:outline-none" />
        </div>
        <button type="button" disabled={busy || !corrected} onClick={() => void submit()} className="rounded-md border border-line bg-raised px-3 py-1.5 text-sm text-muted hover:text-ink disabled:opacity-50">
          Record feedback
        </button>
        {done && <span className="text-xs text-accent">Recorded in the audit trail.</span>}
      </div>
      <p className="mt-2 text-xs text-muted">
        Feedback is stored as data only. It does not retrain the model; a future model version would need its own evaluation.
      </p>
    </Card>
  );
}

/** Keep `getApproval` reachable for the queue deep-link flow. */
export async function loadApproval(id: number): Promise<ApprovalDetail> {
  return getApproval(id);
}

export const WARNING_TEXT = warningLabel;
