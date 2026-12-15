import { Link2, PenLine, Play } from "lucide-react";
import { useRef, useState } from "react";
import { fetchGithubIssue, triageIssue } from "../api";
import { AnalysisOutput } from "../components/AnalysisOutput";
import { RequestStatus } from "../components/RequestStatus";
import { PRESETS } from "../presets";
import type { GithubIssue, TriageResponse } from "../types";
import { useSingleFlight } from "../useSingleFlight";
import { type IssueForm, validateForm, validateIssueUrl } from "../validation";

const inputCls = "w-full rounded-md border border-line bg-canvas px-3 py-2 text-sm placeholder:text-muted/60 focus:border-accent/60 focus:outline-none";

export function Analyzer({ onRepoChange }: { onRepoChange: (repo: string) => void }) {
  const [mode, setMode] = useState<"manual" | "url">("manual");
  const [form, setForm] = useState<IssueForm>({ repo: "frappe/erpnext", title: "", body: "" });
  const [url, setUrl] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [source, setSource] = useState<GithubIssue | null>(null);
  const req = useSingleFlight<TriageResponse>();
  const lastAction = useRef<(() => Promise<TriageResponse>) | null>(null);

  const start = (action: () => Promise<TriageResponse>) => {
    lastAction.current = action;
    void req.run(action);
  };

  const analyse = (f: IssueForm) => {
    const errs = validateForm(f);
    setErrors(errs);
    if (Object.keys(errs).length) return;
    const repo = f.repo.trim().toLowerCase();
    setSource(null);
    onRepoChange(repo);
    start(() => triageIssue({ title: f.title.trim(), body: f.body, repo }));
  };

  const importUrl = () => {
    const err = validateIssueUrl(url);
    setErrors(err ? { url: err } : {});
    if (err) return;
    setSource(null);
    start(async () => {
      const issue = await fetchGithubIssue(url.trim());
      setForm({ repo: issue.repo, title: issue.title, body: issue.body });
      setSource(issue);
      onRepoChange(issue.repo);
      return triageIssue({ title: issue.title.slice(0, 512) || "(untitled)", body: issue.body, repo: issue.repo, issue_number: issue.number });
    });
  };

  const tab = (m: "manual" | "url", label: string, Icon: typeof PenLine) => (
    <button
      type="button"
      role="tab"
      aria-selected={mode === m}
      onClick={() => setMode(m)}
      className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs ${mode === m ? "bg-raised text-ink" : "text-muted hover:text-ink"}`}
    >
      <Icon className="h-3.5 w-3.5" aria-hidden /> {label}
    </button>
  );

  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,26rem)_minmax(0,1fr)]">
      <div className="space-y-4">
        <div>
          <h2 className="text-lg font-semibold">Issue Analyzer</h2>
          <p className="text-sm text-muted">Every result below comes from the live model API.</p>
        </div>
        <div role="tablist" className="inline-flex rounded-lg border border-line bg-panel p-1">
          {tab("manual", "Manual entry", PenLine)}
          {tab("url", "GitHub issue URL", Link2)}
        </div>

        {mode === "url" ? (
          <form
            className="space-y-3 rounded-lg border border-line bg-panel p-4"
            onSubmit={(e) => {
              e.preventDefault();
              importUrl();
            }}
          >
            <label className="block text-xs text-muted" htmlFor="issue-url">
              Public GitHub issue URL
            </label>
            <input id="issue-url" className={`${inputCls} font-mono`} placeholder="https://github.com/frappe/erpnext/issues/12345" value={url} onChange={(e) => setUrl(e.target.value)} />
            {errors.url && <p className="text-xs text-red-300">{errors.url}</p>}
            <button type="submit" disabled={req.loading} className="inline-flex items-center gap-1.5 rounded-md bg-accent px-3 py-2 text-sm font-medium text-canvas hover:bg-accent-strong disabled:opacity-50">
              <Play className="h-4 w-4" aria-hidden /> Fetch &amp; Analyse
            </button>
            <p className="text-xs text-muted">Fetched read-only through the API server. Pull requests are rejected.</p>
          </form>
        ) : (
          <form
            noValidate
            className="space-y-3 rounded-lg border border-line bg-panel p-4"
            onSubmit={(e) => {
              e.preventDefault();
              analyse(form);
            }}
          >
            <div>
              <label className="mb-1 block text-xs text-muted" htmlFor="repo">
                Repository
              </label>
              <input id="repo" className={`${inputCls} font-mono`} value={form.repo} onChange={(e) => setForm({ ...form, repo: e.target.value })} />
              {errors.repo && <p className="mt-1 text-xs text-red-300">{errors.repo}</p>}
            </div>
            <div>
              <label className="mb-1 block text-xs text-muted" htmlFor="title">
                Issue title
              </label>
              <input id="title" className={inputCls} value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} />
              {errors.title && <p className="mt-1 text-xs text-red-300">{errors.title}</p>}
            </div>
            <div>
              <label className="mb-1 block text-xs text-muted" htmlFor="body">
                Issue body
              </label>
              <textarea id="body" rows={9} className={`${inputCls} font-mono text-xs`} value={form.body} onChange={(e) => setForm({ ...form, body: e.target.value })} />
              {errors.body && <p className="mt-1 text-xs text-red-300">{errors.body}</p>}
            </div>
            <button type="submit" disabled={req.loading} className="inline-flex items-center gap-1.5 rounded-md bg-accent px-3 py-2 text-sm font-medium text-canvas hover:bg-accent-strong disabled:opacity-50">
              <Play className="h-4 w-4" aria-hidden /> Analyse Issue
            </button>
          </form>
        )}

        <div>
          <p className="mb-2 text-xs text-muted">Sample inputs (written for this demo, scored live)</p>
          <div className="flex flex-wrap gap-2">
            {PRESETS.map((p) => (
              <button
                key={p.id}
                type="button"
                disabled={req.loading}
                onClick={() => {
                  setMode("manual");
                  setForm(p.form);
                  analyse(p.form);
                }}
                className="rounded-full border border-line bg-panel px-3 py-1 text-xs hover:border-accent/60 hover:text-accent disabled:opacity-50"
              >
                {p.label}
              </button>
            ))}
          </div>
        </div>
      </div>

      <div className="min-w-0 space-y-4" aria-live="polite">
        <RequestStatus loading={req.loading} slow={req.slow} error={req.error} onRetry={() => lastAction.current && start(lastAction.current)} label="Analysing issue" />
        {req.data && <AnalysisOutput result={req.data} issue={source} />}
        {!req.loading && !req.error && !req.data && (
          <div className="rounded-lg border border-dashed border-line p-8 text-center text-sm text-muted">Enter an issue or pick a sample to see the model's triage.</div>
        )}
      </div>
    </div>
  );
}
