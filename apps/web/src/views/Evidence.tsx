import { FlaskConical, ShieldAlert, Split, TriangleAlert } from "lucide-react";
import { useEffect, type ReactNode } from "react";
import { fetchMetrics } from "../api";
import { RequestStatus } from "../components/RequestStatus";
import { Card, Pill, fmt, pct } from "../components/ui";
import type { ModelMetrics } from "../types";
import { useSingleFlight } from "../useSingleFlight";

const ci = (x?: [number, number]) => (x ? `[${fmt(x[0])}, ${fmt(x[1])}]` : "—");

export function Evidence() {
  const req = useSingleFlight<ModelMetrics>();
  const run = req.run;
  useEffect(() => {
    void run(fetchMetrics);
  }, [run]);
  const m = req.data;
  return (
    <div className="space-y-4">
      <div>
        <h2 className="text-lg font-semibold">Model Evidence</h2>
        <p className="text-sm text-muted">Read-only. Every number is loaded from the committed evaluation files via /model/metrics.</p>
      </div>
      <RequestStatus loading={req.loading} slow={req.slow} error={req.error} onRetry={() => void run(fetchMetrics)} label="Loading evaluation evidence" />
      {m && <EvidenceBody m={m} />}
    </div>
  );
}

function Callout({ icon, title, children }: { icon: ReactNode; title: string; children: ReactNode }) {
  return (
    <div className="rounded-lg border border-amber-400/30 bg-panel p-4">
      <p className="flex items-center gap-2 text-sm font-semibold text-amber-200">
        {icon} {title}
      </p>
      <div className="mt-2 space-y-1 text-sm text-muted">{children}</div>
    </div>
  );
}

function EvidenceBody({ m }: { m: ModelMetrics }) {
  const cm = m.test.confusion_matrix;
  const docs = m.transfer.frappe_documentation;
  const qs = m.transfer.frappe_question_support_ablation;
  const svc = m.comparison.find((c) => c.id === m.selected_model);
  return (
    <div className="space-y-4">
      <Card title="Selected model" badge={<span className="font-mono text-[11px] text-muted">{m.model.version}</span>}>
        <div className="grid gap-3 text-sm sm:grid-cols-2 lg:grid-cols-4">
          <Stat label="Test Macro-F1" value={svc ? fmt(svc.macro_f1, 4) : "—"} sub={svc ? `95% CI ${ci(svc.macro_f1_95ci)}` : undefined} />
          <Stat label="Test accuracy" value={svc ? fmt(svc.accuracy, 4) : "—"} sub={svc ? `n = ${svc.n}` : undefined} />
          <Stat label="Review threshold" value={fmt(m.abstention.val.threshold, 2)} sub="chosen on validation" />
          <Stat label="Splits (train / val / test)" value={`${m.split_sizes.train} / ${m.split_sizes.val} / ${m.split_sizes.test}`} />
        </div>
        <p className="mt-3 text-xs text-muted">{m.model.type}</p>
        <p className="mt-1 text-xs text-muted">Inputs: {m.model.inputs}</p>
      </Card>

      <Card title="Model comparison (held-out test split)">
        <div className="overflow-x-auto">
          <table className="w-full min-w-[40rem] text-sm">
            <thead className="text-left text-xs text-muted">
              <tr className="border-b border-line">
                <th className="py-2 pr-3 font-normal">Model</th>
                <th className="py-2 pr-3 font-normal">Macro-F1 [95% CI]</th>
                <th className="py-2 pr-3 font-normal">Accuracy</th>
                <th className="py-2 pr-3 font-normal">ECE</th>
                <th className="py-2 pr-3 font-normal">Brier</th>
                <th className="py-2 font-normal">Log loss</th>
              </tr>
            </thead>
            <tbody className="font-mono text-xs">
              {m.comparison.map((c) => (
                <tr key={c.id} className={`border-b border-line/60 ${c.id === m.selected_model ? "text-accent" : ""}`}>
                  <td className="py-2 pr-3 font-sans text-sm">
                    {c.name} {c.id === m.selected_model && <Pill tone="accent">deployed</Pill>}
                  </td>
                  <td className="py-2 pr-3">
                    {fmt(c.macro_f1, 4)} <span className="text-muted">{ci(c.macro_f1_95ci)}</span>
                  </td>
                  <td className="py-2 pr-3">{fmt(c.accuracy, 4)}</td>
                  <td className="py-2 pr-3">{c.calibration ? fmt(c.calibration.ece_top1, 4) : "—"}</td>
                  <td className="py-2 pr-3">{c.calibration ? fmt(c.calibration.brier_multiclass, 4) : "—"}</td>
                  <td className="py-2">{c.calibration ? fmt(c.calibration.log_loss, 4) : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>

      <div className="grid gap-4 xl:grid-cols-2">
        <Card title="Per-class metrics (test)">
          <table className="w-full text-sm" aria-label="Per-class metrics">
            <thead className="text-left text-xs text-muted">
              <tr className="border-b border-line">
                <th className="py-2 font-normal">Class</th>
                <th className="py-2 text-right font-normal">Precision</th>
                <th className="py-2 text-right font-normal">Recall</th>
                <th className="py-2 text-right font-normal">F1</th>
                <th className="py-2 text-right font-normal">Support</th>
              </tr>
            </thead>
            <tbody className="font-mono text-xs">
              {Object.entries(m.test.per_class).map(([cls, v]) => (
                <tr key={cls} className="border-b border-line/60">
                  <td className="py-2 font-sans text-sm">{cls}</td>
                  <td className="py-2 text-right">{fmt(v.precision, 4)}</td>
                  <td className="py-2 text-right">{fmt(v.recall, 4)}</td>
                  <td className={`py-2 text-right ${v.f1 === 0 ? "text-red-300" : ""}`}>{fmt(v.f1, 4)}</td>
                  <td className="py-2 text-right text-muted">{v.support}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>

        <Card title="Confusion matrix (test, rows = true, columns = predicted)">
          <div className="overflow-x-auto">
            <table className="w-full min-w-[22rem] table-fixed border-separate border-spacing-1 text-xs" aria-label="Confusion matrix">
              <thead>
                <tr>
                  <th className="w-28" />
                  {cm.labels.map((l) => (
                    <th key={l} className="pb-1 text-center font-normal text-muted">
                      {l}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {cm.rows_true_cols_pred.map((row, i) => {
                  const total = row.reduce((a, b) => a + b, 0) || 1;
                  return (
                    <tr key={cm.labels[i]}>
                      <th className="pr-2 text-right font-normal text-muted">{cm.labels[i]}</th>
                      {row.map((v, j) => (
                        <td
                          key={j}
                          title={`${pct(v / total)} of true ${cm.labels[i]}`}
                          className={`h-12 rounded text-center font-mono ${i === j ? "outline outline-1 outline-accent/40" : ""}`}
                          style={{ backgroundColor: `rgba(190, 242, 100, ${(0.06 + 0.7 * (v / total)).toFixed(3)})`, color: v / total > 0.5 ? "#0b0c0e" : undefined }}
                        >
                          {v}
                        </td>
                      ))}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <p className="mt-2 text-xs text-muted">Shading is the share of each true-class row.</p>
        </Card>
      </div>

      <Card title="Abstention (human review below threshold)">
        <p className="text-sm text-muted">{m.abstention.rule}</p>
        <div className="mt-3 grid gap-3 sm:grid-cols-2">
          {(["val", "test"] as const).map((s) => (
            <div key={s} className="rounded border border-line bg-raised p-3 text-sm">
              <p className="text-xs uppercase tracking-wider text-muted">{s === "val" ? "Validation" : "Test"}</p>
              <p className="mt-1 font-mono text-xs">
                coverage {fmt(m.abstention[s].coverage, 4)} · selective accuracy {fmt(m.abstention[s].selective_accuracy, 4)} · selective macro-F1 {fmt(m.abstention[s].selective_macro_f1, 4)}
              </p>
            </div>
          ))}
        </div>
      </Card>

      <div className="grid gap-4 lg:grid-cols-2">
        <Callout icon={<TriangleAlert className="h-4 w-4" aria-hidden />} title="Frappe Documentation: small sample, domain shift">
          <p>
            Documentation recall on the {docs.n} held-out Frappe Documentation issues is <span className="font-mono text-ink">{fmt(docs.recall_Documentation, 4)}</span> (95% Wilson CI{" "}
            <span className="font-mono">{ci(docs.recall_95ci_wilson)}</span>). The class was learned mostly from scikit-learn issues.
          </p>
          <p>{m.known_limitations.documentation}</p>
        </Callout>
        <Callout icon={<ShieldAlert className="h-4 w-4" aria-hidden />} title="Question/Support: always routed to human review">
          <p>
            Test F1 is <span className="font-mono text-ink">{fmt(m.test.per_class["Question/Support"]?.f1 ?? 0, 4)}</span>. With Frappe questions held out of training, recall on {qs.n} of them was{" "}
            <span className="font-mono text-ink">{fmt(qs["recall_Question/Support"], 4)}</span> (95% CI <span className="font-mono">{ci(qs.recall_95ci_wilson)}</span>).
          </p>
          <p>{m.known_limitations.question_support}</p>
        </Callout>
        <Callout icon={<FlaskConical className="h-4 w-4" aria-hidden />} title="Duplicate retrieval: experimental">
          <p>
            {m.duplicates.candidates.total} candidate pairs, {m.duplicates.candidates.manually_verified} manually verified. Precision@5, Recall@5 and MRR:{" "}
            {m.duplicates.metrics ? "see source file" : <span className="text-ink">not measured</span>}.
          </p>
          <p>{m.duplicates.status}</p>
        </Callout>
        <Callout icon={<Split className="h-4 w-4" aria-hidden />} title="Repository shortcut">
          <p>
            Text alone identifies the repository with accuracy <span className="font-mono text-ink">{fmt(m.shortcut.repo_predictability_from_text.four_repo_accuracy, 4)}</span> across the four repositories, so part of the
            model's signal is repository identity. Four-class generalisation is not demonstrated.
          </p>
          <p>{m.known_limitations.generalisation}</p>
        </Callout>
      </div>

      <Card title="Test accuracy per repository">
        <ul className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
          {Object.entries(m.per_repo).map(([repo, r]) => (
            <li key={repo} className="rounded border border-line bg-raised p-3">
              <p className="font-mono text-xs">{repo}</p>
              <p className="mt-1 font-mono text-lg">{fmt(r.accuracy, 4)}</p>
              <p className="text-xs text-muted">
                n = {r.n} · CI {ci(r.accuracy_95ci_wilson)}
              </p>
            </li>
          ))}
        </ul>
      </Card>

      <Card title="Provenance">
        <dl className="space-y-1 font-mono text-[11px] text-muted">
          <div className="break-all">
            <dt className="inline text-ink">model artifact</dt> <dd className="inline">{m.model.artifact.sha256}</dd>
          </div>
          <div className="break-all">
            <dt className="inline text-ink">dataset</dt> <dd className="inline">{m.model.training_data.dataset_sha256}</dd>
          </div>
          <div className="break-all">
            <dt className="inline text-ink">manifest</dt> <dd className="inline">{m.model.training_data.manifest_sha256}</dd>
          </div>
          {m.sources.map((s) => (
            <div key={s.path} className="break-all">
              <dt className="inline text-ink">{s.path}</dt> <dd className="inline">{s.sha256}</dd>
            </div>
          ))}
        </dl>
      </Card>
    </div>
  );
}

function Stat({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div>
      <p className="text-xs text-muted">{label}</p>
      <p className="font-mono text-xl">{value}</p>
      {sub && <p className="font-mono text-[11px] text-muted">{sub}</p>}
    </div>
  );
}
