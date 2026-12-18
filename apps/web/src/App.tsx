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
  Menu,
  PanelLeftClose,
  PanelLeftOpen,
  ScanSearch,
  ShieldCheck,
  X,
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

const SIDEBAR_KEY = "hawkeye.sidebar.collapsed";

const NAV: { id: View; label: string; Icon: typeof ActivityIcon; protected?: boolean; group: "workspace" | "maintainer" }[] = [
  { id: "overview", label: "Overview", Icon: LayoutDashboard, protected: true, group: "workspace" },
  { id: "analyzer", label: "Issue Analyzer", Icon: ScanSearch, group: "workspace" },
  { id: "demo", label: "Snapshot & Live Queue", Icon: Database, group: "workspace" },
  { id: "evidence", label: "Model Evidence", Icon: FlaskConical, group: "workspace" },
  { id: "queue", label: "Triage Queue", Icon: ListChecks, protected: true, group: "maintainer" },
  { id: "approvals", label: "Approvals", Icon: ShieldCheck, protected: true, group: "maintainer" },
  { id: "activity", label: "Activity", Icon: ActivityIcon, protected: true, group: "maintainer" },
];

function readCollapsed() {
  try {
    return localStorage.getItem(SIDEBAR_KEY) === "1";
  } catch {
    return false;
  }
}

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
    <button type="button" onClick={onRetry} title="Retry health check" className="inline-flex items-center gap-1.5 rounded-full border border-danger/40 bg-danger/10 px-2.5 py-1 text-xs text-danger hover:border-danger">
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
    <div className="glass-panel mx-auto max-w-lg space-y-4 rounded-2xl p-6">
      <div>
        <h2 className="text-lg font-semibold">Maintainer sign-in</h2>
        <p className="mt-1 text-sm text-muted">
          Approvals, the triage queue and the activity log are only visible to maintainers listed in the server&apos;s allowlist. The server enforces this on every
          request; hiding a button is not the protection.
        </p>
      </div>

      {auth.me?.oauth_configured && (
        <button type="button" onClick={() => void startOauth()} className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-accent px-3 py-2 text-sm font-medium text-canvas hover:bg-accent-strong">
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
            <input id="dev-login" value={login} onChange={(e) => setLogin(e.target.value)} className="w-full rounded-xl border border-line bg-canvas/70 px-3 py-2 font-mono text-sm focus:border-accent/60 focus:outline-none" />
            <button type="submit" disabled={busy} className="inline-flex items-center gap-1.5 rounded-xl border border-line bg-raised px-3 py-2 text-sm hover:border-accent/60 disabled:opacity-50">
              <LogIn className="h-4 w-4" aria-hidden /> Sign in
            </button>
          </div>
          <p className="text-[11px] text-muted">The login must appear in ALLOWED_MAINTAINERS. This path is disabled unless explicitly enabled for local use.</p>
        </form>
      )}

      {!auth.me?.oauth_configured && !auth.me?.dev_login_enabled && (
        <p className="rounded-xl border border-warn/40 bg-warn/10 p-3 text-sm text-warn">
          No sign-in method is configured on this server. Set GitHub OAuth credentials (GITHUB_CLIENT_ID / GITHUB_CLIENT_SECRET) for production, or
          AUTH_DEV_LOGIN=1 for local development.
        </p>
      )}

      {error && (
        <p role="alert" className="rounded-xl border border-danger/40 bg-danger/10 p-2 text-sm text-danger">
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

function NavButtons({
  view,
  go,
  authenticated,
  collapsed,
}: {
  view: View;
  go: (v: View) => void;
  authenticated: boolean;
  collapsed: boolean;
}) {
  const groups: { id: "workspace" | "maintainer"; label: string }[] = [
    { id: "workspace", label: "Workspace" },
    { id: "maintainer", label: "Maintainer" },
  ];
  return (
    <div className="flex min-h-0 flex-1 flex-col gap-4">
      {groups.map((group) => (
        <div key={group.id}>
          {!collapsed && <p className="px-3 pb-2 text-[10px] font-semibold uppercase tracking-[0.18em] text-muted">{group.label}</p>}
          <div className="flex flex-col gap-1">
            {NAV.filter((item) => item.group === group.id).map(({ id, label, Icon, protected: needsAuth }) => (
              <button
                key={id}
                type="button"
                onClick={() => go(id)}
                aria-current={view === id ? "page" : undefined}
                aria-label={label}
                title={collapsed ? label : undefined}
                className={`inline-flex items-center gap-2 rounded-xl px-3 py-2 text-sm ${collapsed ? "justify-center px-0" : ""} ${view === id ? "bg-raised text-ink shadow-[inset_0_0_0_1px_color-mix(in_srgb,var(--color-accent)_35%,transparent)]" : "text-muted hover:bg-raised/60 hover:text-ink"} ${needsAuth && !authenticated ? "opacity-60" : ""}`}
              >
                <Icon className={`h-4 w-4 shrink-0 ${view === id ? "text-accent" : ""}`} aria-hidden />
                <span className={collapsed ? "sr-only" : ""}>{label}</span>
              </button>
            ))}
          </div>
        </div>
      ))}
    </div>
  );
}

function SessionFooter({
  auth,
  authenticated,
  collapsed,
}: {
  auth: ReturnType<typeof useAuth>;
  authenticated: boolean;
  collapsed: boolean;
}) {
  return (
    <div className={`mt-auto pt-4 ${collapsed ? "px-1" : "px-3"}`}>
      {authenticated ? (
        <div className={`space-y-2 ${collapsed ? "flex flex-col items-center" : ""}`}>
          <p className="flex items-center gap-1.5 text-xs text-accent" title={auth.me?.login ?? undefined}>
            <CircleCheck className="h-3.5 w-3.5" aria-hidden />
            <span className={collapsed ? "sr-only" : ""}>{auth.me?.login}</span>
          </p>
          <button type="button" onClick={() => void auth.logout()} aria-label="Sign out" title="Sign out" className="inline-flex items-center gap-1.5 text-[11px] text-muted hover:text-ink">
            <LogOut className="h-3 w-3" aria-hidden />
            <span className={collapsed ? "sr-only" : ""}>Sign out</span>
          </button>
        </div>
      ) : (
        <p className={`text-[11px] leading-relaxed text-muted ${collapsed ? "sr-only" : ""}`}>Read-only views are open. Sign in as a maintainer to review and approve GitHub actions.</p>
      )}
      <p className={`mt-3 text-[11px] leading-relaxed text-muted ${collapsed ? "sr-only" : ""}`}>HawkEye only writes to GitHub after a maintainer approves a specific action.</p>
    </div>
  );
}

export function App() {
  const [view, setView] = useState<View>("analyzer");
  const [visited, setVisited] = useState<Set<View>>(() => new Set<View>(["analyzer"]));
  const [repoContext, setRepoContext] = useState("frappe/erpnext");
  const [focusProposal, setFocusProposal] = useState<number | null>(null);
  const [collapsed, setCollapsed] = useState(readCollapsed);
  const [drawer, setDrawer] = useState(false);
  const health = useSingleFlight<Health>();
  const runHealth = health.run;
  const checkHealth = useCallback(() => void runHealth(getHealth), [runHealth]);
  const auth = useAuth();
  useEffect(() => {
    checkHealth();
  }, [checkHealth]);

  useEffect(() => {
    try {
      localStorage.setItem(SIDEBAR_KEY, collapsed ? "1" : "0");
    } catch {
      /* ignore quota / private mode */
    }
  }, [collapsed]);

  useEffect(() => {
    if (!drawer) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setDrawer(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [drawer]);

  const authenticated = auth.me?.authenticated === true;
  const csrf = auth.me?.csrf_token ?? null;

  const go = (v: View) => {
    setView(v);
    setVisited((s) => new Set(s).add(v));
    setDrawer(false);
  };

  const openProposal = (id: number) => {
    setFocusProposal(id);
    go("approvals");
  };

  const sidebarWidth = collapsed ? "var(--sidebar-collapsed)" : "var(--sidebar-expanded)";

  const brand = (compact: boolean) => (
    <div className={`flex items-center gap-2 ${compact ? "justify-center" : "px-2"}`}>
      <span className="flex h-8 w-8 items-center justify-center rounded-xl border border-accent/30 bg-accent/10">
        <ActivityIcon className="h-4 w-4 text-accent" aria-hidden />
      </span>
      {!compact && <span className="font-semibold tracking-tight">HawkEye-git</span>}
    </div>
  );

  return (
    <div className="flex min-h-screen flex-col text-ink md:flex-row">
      <aside
        data-testid="desktop-sidebar"
        data-collapsed={collapsed ? "true" : "false"}
        style={{ width: sidebarWidth }}
        className="glass-panel sticky top-0 hidden h-screen shrink-0 flex-col border-r border-white/10 px-3 py-5 md:flex"
      >
        <div className="mb-6 flex items-center justify-between gap-2">
          {brand(collapsed)}
          <button
            type="button"
            onClick={() => setCollapsed((v) => !v)}
            aria-pressed={collapsed}
            aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            className="rounded-lg border border-line p-1.5 text-muted hover:text-ink"
          >
            {collapsed ? <PanelLeftOpen className="h-4 w-4" aria-hidden /> : <PanelLeftClose className="h-4 w-4" aria-hidden />}
          </button>
        </div>
        <nav aria-label="Workspace" className="flex min-h-0 flex-1 flex-col">
          <NavButtons view={view} go={go} authenticated={authenticated} collapsed={collapsed} />
          <SessionFooter auth={auth} authenticated={authenticated} collapsed={collapsed} />
        </nav>
      </aside>

      {drawer && (
        <div className="fixed inset-0 z-50 md:hidden">
          <button type="button" aria-label="Dismiss navigation" className="absolute inset-0 bg-canvas/70 backdrop-blur-sm" onClick={() => setDrawer(false)} />
          <div
            role="dialog"
            aria-modal="true"
            aria-label="Navigation"
            className="glass-panel absolute inset-y-0 left-0 flex w-[min(20rem,86vw)] flex-col border-r border-white/10 p-4 shadow-2xl"
          >
            <div className="mb-5 flex items-center justify-between">
              {brand(false)}
              <button type="button" onClick={() => setDrawer(false)} aria-label="Close navigation" className="rounded-lg border border-line p-1.5 text-muted hover:text-ink">
                <X className="h-4 w-4" aria-hidden />
              </button>
            </div>
            <nav aria-label="Mobile workspace" className="flex min-h-0 flex-1 flex-col">
              <NavButtons view={view} go={go} authenticated={authenticated} collapsed={false} />
              <SessionFooter auth={auth} authenticated={authenticated} collapsed={false} />
            </nav>
          </div>
        </div>
      )}

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="glass-panel sticky top-0 z-20 flex flex-wrap items-center justify-between gap-2 border-b border-white/10 px-4 py-3 md:px-8">
          <div className="flex min-w-0 items-center gap-3">
            <button
              type="button"
              className="rounded-lg border border-line p-1.5 text-muted hover:text-ink md:hidden"
              aria-label="Open navigation"
              aria-expanded={drawer}
              onClick={() => setDrawer(true)}
            >
              <Menu className="h-4 w-4" aria-hidden />
            </button>
            <h1 className="text-base font-semibold tracking-tight">HawkEye-git</h1>
            <span className="hidden text-xs text-muted sm:inline">Signal Intelligence Console</span>
            <span className="inline-flex items-center gap-1 truncate rounded-full border border-line px-2 py-0.5 font-mono text-xs text-muted" title="Active repository">
              <Github className="h-3 w-3" aria-hidden /> {repoContext}
            </span>
          </div>
          <HealthPill health={health} onRetry={checkHealth} />
        </header>
        <main className="flex-1 px-4 py-6 md:px-8">
          {visited.has("overview") && (
            <div hidden={view !== "overview"}>
              {authenticated ? <Overview onOpenApprovals={() => go("approvals")} onOpenActivity={() => go("activity")} /> : <AuthGate auth={auth} />}
            </div>
          )}
          {visited.has("analyzer") && (
            <div hidden={view !== "analyzer"}>
              <Analyzer onRepoChange={setRepoContext} />
            </div>
          )}
          {visited.has("queue") && (
            <div hidden={view !== "queue"}>{authenticated ? <Queue onOpenProposal={openProposal} /> : <AuthGate auth={auth} />}</div>
          )}
          {visited.has("approvals") && (
            <div hidden={view !== "approvals"}>
              {authenticated ? <Approvals csrf={csrf} initialProposalId={focusProposal} onExecuted={() => setVisited((s) => new Set(s).add("activity"))} /> : <AuthGate auth={auth} />}
            </div>
          )}
          {visited.has("activity") && <div hidden={view !== "activity"}>{authenticated ? <Activity /> : <AuthGate auth={auth} />}</div>}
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
