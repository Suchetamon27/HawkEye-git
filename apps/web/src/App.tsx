import {
  Activity as ActivityIcon,
  CircleCheck,
  CircleX,
  Database,
  FlaskConical,
  Github,
  LayoutDashboard,
  ListChecks,
  Loader2,
  LogIn,
  LogOut,
  ScanSearch,
  ScrollText,
  ShieldCheck,
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { getHealth, getGithubAuthorizeUrl } from "./api";
import { RequestStatus } from "./components/RequestStatus";
import type { Health } from "./types";
import { useAuth } from "./useAuth";
import { useSingleFlight } from "./useSingleFlight";
import { Activity } from "./views/Activity";
import { Analyzer } from "./views/Analyzer";
import { Approvals } from "./views/Approvals";
import { DemoQueue } from "./views/DemoQueue";
import { Evidence } from "./views/Evidence";
import { Overview } from "./views/Overview";
import { Queue } from "./views/Queue";

type View = "overview" | "analyzer" | "queue" | "demo" | "approvals" | "activity" | "evidence";

const NAV: { id: View; label: string; short: string; Icon: typeof ActivityIcon; protected?: boolean }[] = [
  { id: "overview", label: "Overview", short: "Overview", Icon: LayoutDashboard, protected: true },
  { id: "analyzer", label: "Issue Analyzer", short: "Analyzer", Icon: ScanSearch },
  { id: "queue", label: "Triage Queue", short: "Queue", Icon: ListChecks, protected: true },
  { id: "approvals", label: "Approvals", short: "Approvals", Icon: ShieldCheck, protected: true },
  { id: "activity", label: "Activity", short: "Activity", Icon: ActivityIcon, protected: true },
  { id: "demo", label: "Snapshot & Live Queue", short: "Snapshot", Icon: Database },
  { id: "evidence", label: "Model Evidence", short: "Evidence", Icon: FlaskConical },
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

function SignInPanel({ auth }: { auth: ReturnType<typeof useAuth> }) {
  const [login, setLogin] = useState("maintainer");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [oauthUrl, setOauthUrl] = useState<string | null>(null);
  const caps = auth.me?.capabilities;

  const startOauth = async () => {
    setError(null);
    try {
      const { authorize_url } = await getGithubAuthorizeUrl();
      setOauthUrl(authorize_url);
      window.location.href = authorize_url;
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  return (
    <div className="mx-auto max-w-lg space-y-4 rounded-lg border border-line bg-panel p-6">
      <div>
        <h2 className="text-lg font-semibold">Maintainer sign-in</h2>
        <p className="mt-1 text-sm text-muted">
          Approvals, the triage queue and the activity log are only visible to maintainers listed in the server&apos;s allowlist. The server enforces this on every
          request; hiding a button is not the protection.
        </p>
      </div>

      {auth.me?.oauth_configured && (
        <button type="button" onClick={() => void startOauth()} className="inline-flex w-full items-center justify-center gap-2 rounded-md bg-accent px-3 py-2 text-sm font-medium text-canvas hover:bg-accent-strong">
          <Github className="h-4 w-4" aria-hidden /> Sign in with GitHub
        </button>
      )}
      {oauthUrl && <p className="break-all text-[11px] text-muted">Redirecting to {oauthUrl}</p>}

      {auth.me?.dev_login_enabled && (
        <form
          className="space-y-2 border-t border-line pt-4"
          onSubmit={async (e) => {
            e.preventDefault();
            setBusy(true);
            setError(null);
            try {
              await auth.devLogin(login);
            } catch (err) {
              setError(err instanceof Error ? err.message : String(err));
            } finally {
              setBusy(false);
            }
          }}
        >
          <label htmlFor="dev-login" className="block text-xs text-muted">
            Local development login (AUTH_DEV_LOGIN=1)
          </label>
          <div className="flex gap-2">
            <input id="dev-login" value={login} onChange={(e) => setLogin(e.target.value)} className="w-full rounded-md border border-line bg-canvas px-3 py-2 font-mono text-sm focus:border-accent/60 focus:outline-none" />
            <button type="submit" disabled={busy} className="inline-flex items-center gap-1.5 rounded-md border border-line bg-raised px-3 py-2 text-sm hover:border-accent/60 disabled:opacity-50">
              <LogIn className="h-4 w-4" aria-hidden /> Sign in
            </button>
          </div>
          <p className="text-[11px] text-muted">The login must appear in ALLOWED_MAINTAINERS. This path is disabled unless explicitly enabled for local use.</p>
        </form>
      )}

      {!auth.me?.oauth_configured && !auth.me?.dev_login_enabled && (
        <p className="rounded border border-amber-400/40 bg-amber-400/10 p-3 text-sm text-amber-100">
          No sign-in method is configured on this server. Set GitHub OAuth credentials (GITHUB_CLIENT_ID / GITHUB_CLIENT_SECRET) for production, or
          AUTH_DEV_LOGIN=1 for local development.
        </p>
      )}

      {error && (
        <p role="alert" className="rounded border border-red-400/40 bg-red-400/10 p-2 text-sm text-red-200">
          {error}
        </p>
      )}

      {caps && (
        <dl className="grid gap-1 border-t border-line pt-4 text-[11px] text-muted sm:grid-cols-2">
          {Object.entries(caps).map(([key, value]) => (
            <div key={key} className="flex items-center justify-between gap-2">
              <dt className="truncate">{key.replace(/_/g, " ")}</dt>
              <dd className={value ? "text-accent" : "text-muted"}>{value ? "configured" : "off"}</dd>
            </div>
          ))}
        </dl>
      )}
    </div>
  );
}

export function App() {
  const [view, setView] = useState<View>("analyzer");
  const [visited, setVisited] = useState<Set<View>>(() => new Set<View>(["analyzer"]));
  const [repoContext, setRepoContext] = useState("frappe/erpnext");
  const [focusProposal, setFocusProposal] = useState<number | null>(null);
  const health = useSingleFlight<Health>();
  const runHealth = health.run;
  const checkHealth = useCallback(() => void runHealth(getHealth), [runHealth]);
  const auth = useAuth();
  useEffect(() => {
    checkHealth();
  }, [checkHealth]);

  const authenticated = auth.me?.authenticated === true;
  const csrf = auth.me?.csrf_token ?? null;

  const go = (v: View) => {
    setView(v);
    setVisited((s) => new Set(s).add(v));
  };

  const openProposal = (id: number) => {
    setFocusProposal(id);
    go("approvals");
  };

  return (
    <div className="flex min-h-screen flex-col bg-canvas text-ink md:flex-row">
      <nav aria-label="Workspace" className="flex shrink-0 items-center gap-1 overflow-x-auto border-b border-line bg-panel px-2 py-2 md:sticky md:top-0 md:h-screen md:w-56 md:flex-col md:items-stretch md:border-b-0 md:border-r md:px-3 md:py-5">
        <div className="mr-2 hidden items-center gap-2 px-2 pb-6 md:flex">
          <ActivityIcon className="h-5 w-5 text-accent" aria-hidden />
          <span className="font-semibold tracking-tight">HawkEye-git</span>
        </div>
        {NAV.map(({ id, label, short, Icon, protected: needsAuth }) => (
          <button
            key={id}
            type="button"
            onClick={() => go(id)}
            aria-current={view === id ? "page" : undefined}
            aria-label={label}
            className={`inline-flex shrink-0 items-center gap-2 rounded-md px-3 py-2 text-sm ${view === id ? "bg-raised text-ink" : "text-muted hover:text-ink"} ${needsAuth && !authenticated ? "opacity-60" : ""}`}
          >
            <Icon className={`h-4 w-4 ${view === id ? "text-accent" : ""}`} aria-hidden />
            <span className="sm:hidden">{short}</span>
            <span className="hidden sm:inline">{label}</span>
          </button>
        ))}
        <div className="mt-auto hidden px-3 pt-4 md:block">
          {authenticated ? (
            <div className="space-y-2">
              <p className="flex items-center gap-1.5 text-xs text-accent">
                <CircleCheck className="h-3.5 w-3.5" aria-hidden /> {auth.me?.login}
              </p>
              <button type="button" onClick={() => void auth.logout()} className="inline-flex items-center gap-1.5 text-[11px] text-muted hover:text-ink">
                <LogOut className="h-3 w-3" aria-hidden /> Sign out
              </button>
            </div>
          ) : (
            <p className="text-[11px] leading-relaxed text-muted">Read-only views are open. Sign in as a maintainer to review and approve GitHub actions.</p>
          )}
          <p className="mt-3 text-[11px] leading-relaxed text-muted">HawkEye only writes to GitHub after a maintainer approves a specific action.</p>
        </div>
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
          {visited.has("overview") && (
            <div hidden={view !== "overview"}>
              {authenticated ? (
                <Overview onOpenApprovals={() => go("approvals")} onOpenActivity={() => go("activity")} />
              ) : (
                <AuthGate auth={auth} />
              )}
            </div>
          )}
          {visited.has("analyzer") && (
            <div hidden={view !== "analyzer"}>
              <Analyzer onRepoChange={setRepoContext} />
            </div>
          )}
          {visited.has("queue") && (
            <div hidden={view !== "queue"}>
              {authenticated ? <Queue onOpenProposal={openProposal} /> : <AuthGate auth={auth} />}
            </div>
          )}
          {visited.has("approvals") && (
            <div hidden={view !== "approvals"}>
              {authenticated ? <Approvals csrf={csrf} initialProposalId={focusProposal} onExecuted={() => setVisited((s) => new Set(s).add("activity"))} /> : <AuthGate auth={auth} />}
            </div>
          )}
          {visited.has("activity") && (
            <div hidden={view !== "activity"}>
              {authenticated ? <Activity /> : <AuthGate auth={auth} />}
            </div>
          )}
          {visited.has("demo") && (
            <div hidden={view !== "demo"}>
              <DemoQueue onRepoChange={setRepoContext} />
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

function AuthGate({ auth }: { auth: ReturnType<typeof useAuth> }) {
  if (auth.loading) return <RequestStatus loading slow={false} error={null} label="Checking your session" />;
  if (auth.error) return <RequestStatus loading={false} slow={false} error={{ kind: "offline", message: auth.error } as never} onRetry={() => void auth.refresh()} label="Checking your session" />;
  return <SignInPanel auth={auth} />;
}
