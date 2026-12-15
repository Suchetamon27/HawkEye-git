import { CircleCheck, CircleDashed, CircleMinus, CircleX, ExternalLink, Info, ShieldAlert, ShieldCheck, TriangleAlert } from "lucide-react";
import { fieldLabel, reasonLabel, ruleLabel, warningLabel } from "../labels";
import { nextAction } from "../nextAction";
import type { CompletenessCheck, GithubIssue, TriageResponse } from "../types";
import { Card, Pill, URGENCY_TONE, fmt } from "./ui";

export function AnalysisOutput({ result, issue }: { result: TriageResponse; issue?: GithubIssue | null }) {
  return (
    <div className="space-y-4" data-testid="analysis-output">
      {issue && <SourceLine issue={issue} />}
      <ReviewBanner result={result} />
      <NextActionBox result={result} />
      <div className="grid gap-4 xl:grid-cols-2">
        <ClassificationCard result={result} />
        <UrgencyCard result={result} />
        <CompletenessCard result={result} />
        <DuplicatesCard result={result} />
      </div>
    </div>
  );
}

function SourceLine({ issue }: { issue: GithubIssue }) {
  return (
    <div className="flex flex-wrap items-center gap-2 text-xs text-muted">
      <a href={issue.html_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 font-mono text-ink hover:text-accent">
        {issue.repo}#{issue.number} <ExternalLink className="h-3 w-3" aria-hidden />
      </a>
      {issue.phase1_split && <Pill title="This issue is part of the Phase 1 dataset">Phase 1 {issue.phase1_split} split</Pill>}
      {issue.body_truncated && <Pill tone="amber">Body truncated to 65,536 characters</Pill>}
    </div>
  );
}

export function ReviewBanner({ result }: { result: TriageResponse }) {
  const c = result.classification;
  const auto = c.review_status === "auto_triaged";
  return (
    <div className="space-y-2">
      <div
        role="status"
        data-testid="review-banner"
        className={`flex items-start gap-3 rounded-lg border p-4 ${auto ? "border-accent/40 bg-accent/5" : "border-amber-400/50 bg-amber-400/10"}`}
      >
        {auto ? <ShieldCheck className="mt-0.5 h-5 w-5 shrink-0 text-accent" aria-hidden /> : <ShieldAlert className="mt-0.5 h-5 w-5 shrink-0 text-amber-300" aria-hidden />}
        <div className="min-w-0">
          <p className={`font-semibold ${auto ? "text-accent" : "text-amber-200"}`}>
            {auto ? `Model classification: ${c.category}` : "Human review required — category withheld"}
          </p>
          {auto ? (
            <p className="mt-1 text-sm text-muted">
              Confidence <span className="font-mono text-ink">{fmt(c.confidence, 4)}</span> is at or above the threshold <span className="font-mono text-ink">{fmt(c.threshold, 2)}</span>.
            </p>
          ) : (
            <ul className="mt-1 list-disc space-y-0.5 pl-4 text-sm text-amber-100/80">
              {c.review_reasons.map((r) => (
                <li key={r}>{reasonLabel(r)}</li>
              ))}
            </ul>
          )}
        </div>
      </div>
      {c.warnings.map((w) => (
        <div key={w} role="note" data-testid={`warning-${w}`} className="flex items-start gap-3 rounded-lg border border-amber-400/30 bg-panel p-3 text-sm text-amber-100/90">
          <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0 text-amber-300" aria-hidden />
          <span>{warningLabel(w)}</span>
        </div>
      ))}
    </div>
  );
}

function NextActionBox({ result }: { result: TriageResponse }) {
  const a = nextAction(result);
  return (
    <div data-testid="next-action" data-kind={a.kind} className="rounded-lg border border-line bg-raised p-3 text-sm">
      <span className="mr-2 text-[11px] font-semibold uppercase tracking-[0.14em] text-muted">Advisory next action</span>
      <span>{a.text}</span>
      <span className="ml-2 text-xs text-muted">Read-only: HawkEye never labels, comments, assigns or closes on GitHub.</span>
    </div>
  );
}

function ClassificationCard({ result }: { result: TriageResponse }) {
  const c = result.classification;
  const probs = Object.entries(c.probabilities).sort((a, b) => b[1] - a[1]);
  return (
    <Card title="Classification" badge={<span className="font-mono text-[11px] text-muted">{result.model_version}</span>}>
      <div className="flex flex-wrap items-baseline gap-x-6 gap-y-2">
        <div>
          <p className="text-xs text-muted">Assigned category</p>
          <p className="text-xl font-semibold">{c.category ?? <span className="text-amber-200">Withheld</span>}</p>
        </div>
        <div>
          <p className="text-xs text-muted">Model's top candidate</p>
          <p className="text-base">{c.candidate_category}</p>
        </div>
        <div>
          <p className="text-xs text-muted">Calibrated confidence</p>
          <p className="font-mono text-base">
            {fmt(c.confidence, 4)} <span className="text-xs text-muted">/ threshold {fmt(c.threshold, 2)}</span>
          </p>
        </div>
      </div>
      <dl className="mt-4 space-y-1.5">
        {probs.map(([label, p]) => (
          <div key={label} className="grid grid-cols-[8.5rem_1fr_3.5rem] items-center gap-2 text-xs">
            <dt className="truncate text-muted">{label}</dt>
            <div className="h-1.5 rounded bg-raised">
              <div className="h-1.5 rounded bg-accent/70" style={{ width: `${p * 100}%` }} />
            </div>
            <dd className="text-right font-mono">{fmt(p, 4)}</dd>
          </div>
        ))}
      </dl>
      <p className="mt-4 text-xs text-muted">Top explanatory tokens (term weight towards {c.candidate_category})</p>
      {c.explanation.top_terms.length ? (
        <ol className="mt-2 flex flex-wrap gap-1.5" data-testid="top-terms">
          {c.explanation.top_terms.slice(0, 5).map((t) => (
            <li key={t.term} className="rounded border border-line bg-raised px-2 py-0.5 font-mono text-xs">
              {t.term} <span className="text-muted">+{fmt(t.weight, 3)}</span>
            </li>
          ))}
        </ol>
      ) : (
        <p className="mt-2 text-xs text-muted">No known vocabulary terms support the top class.</p>
      )}
      <p className="mt-3 text-xs leading-relaxed text-muted">{c.explanation.summary}</p>
    </Card>
  );
}

function UrgencyCard({ result }: { result: TriageResponse }) {
  const u = result.urgency;
  return (
    <Card title="Rules-Based Urgency Recommendation" badge={<Pill tone={URGENCY_TONE[u.level]}>{u.level}</Pill>}>
      <p className="font-mono text-2xl">
        {u.score}
        <span className="text-sm text-muted"> / 100</span>
      </p>
      {u.signals.length ? (
        <ul className="mt-3 space-y-2" data-testid="urgency-signals">
          {u.signals.map((s) => (
            <li key={s.rule} className="rounded border border-line bg-raised p-2 text-sm">
              <div className="flex items-center justify-between gap-2">
                <span>{ruleLabel(s.rule)}</span>
                <span className="font-mono text-xs text-muted">+{s.points}</span>
              </div>
              <p className="mt-1 break-words font-mono text-xs text-accent">"{s.evidence}"</p>
            </li>
          ))}
        </ul>
      ) : (
        <p className="mt-3 text-sm text-muted">No urgency rules matched.</p>
      )}
      <p className="mt-3 text-xs text-muted">{u.note}</p>
    </Card>
  );
}

const CHECK_STATUS = {
  present: { label: "Present", Icon: CircleCheck, cls: "text-accent" },
  missing: { label: "Missing", Icon: CircleX, cls: "text-red-300" },
  not_applicable: { label: "Not checked / not applicable", Icon: CircleMinus, cls: "text-muted" },
} as const;

function CompletenessCard({ result }: { result: TriageResponse }) {
  const m = result.missing_information;
  const checks: CompletenessCheck[] = m.checks ?? m.missing.map((x) => ({ field: x.field, severity: x.severity, status: "missing" as const }));
  const messages = Object.fromEntries(m.missing.map((x) => [x.field, x.message]));
  const extra = m.missing.filter((x) => !checks.some((c) => c.field === x.field));
  return (
    <Card title="Completeness" badge={<Pill tone={m.complete ? "accent" : "red"}>{m.complete ? "Required fields present" : "Required fields missing"}</Pill>}>
      <p className="mb-2 text-xs text-muted">
        Checked against the model's top candidate: <span className="text-ink">{m.category_checked}</span>
      </p>
      <ul className="space-y-1.5" data-testid="completeness-checks">
        {checks.map((c) => {
          const s = CHECK_STATUS[c.status];
          return (
            <li key={c.field} data-status={c.status} className="text-sm">
              <div className="flex items-center gap-2">
                <s.Icon className={`h-4 w-4 shrink-0 ${s.cls}`} aria-hidden />
                <span className={c.status === "not_applicable" ? "text-muted" : ""}>{fieldLabel(c.field)}</span>
                {c.severity && <span className="text-[11px] text-muted">({c.severity})</span>}
                <span className={`ml-auto text-xs ${s.cls}`}>{s.label}</span>
              </div>
              {c.status === "missing" && messages[c.field] && <p className="ml-6 text-xs text-muted">{messages[c.field]}</p>}
            </li>
          );
        })}
        {extra.map((x) => (
          <li key={x.field} data-status="missing" className="text-sm">
            <div className="flex items-center gap-2">
              <CircleDashed className="h-4 w-4 shrink-0 text-amber-300" aria-hidden />
              <span>{fieldLabel(x.field)}</span>
              <span className="text-[11px] text-muted">({x.severity})</span>
            </div>
            <p className="ml-6 text-xs text-muted">{x.message}</p>
          </li>
        ))}
      </ul>
    </Card>
  );
}

function DuplicatesCard({ result }: { result: TriageResponse }) {
  const d = result.duplicates;
  return (
    <Card title="Duplicate candidates" badge={<Pill tone="amber">Experimental (Similarity Retrieval)</Pill>}>
      {d.status === "index_unavailable" ? (
        <p className="flex items-start gap-2 text-sm text-muted" data-testid="duplicates-empty">
          <Info className="mt-0.5 h-4 w-4 shrink-0" aria-hidden /> The duplicate index is not loaded on this server, so no candidates can be shown.
        </p>
      ) : d.candidates.length ? (
        <ul className="space-y-1.5" data-testid="duplicate-list">
          {d.candidates.map((x) => (
            <li key={x.number} className="flex items-center justify-between gap-2 text-sm">
              <a href={x.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 font-mono hover:text-accent">
                {x.repo}#{x.number} <ExternalLink className="h-3 w-3" aria-hidden />
              </a>
              <span className="font-mono text-xs text-muted">cosine {fmt(x.similarity, 4)}</span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-sm text-muted" data-testid="duplicates-empty">
          No similar issues found in the index for this repository.
        </p>
      )}
      <p className="mt-3 text-xs text-muted">{d.note}</p>
    </Card>
  );
}
