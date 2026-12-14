import { useEffect, useState } from "react";
import { Activity, CircleCheck, CircleX, Github } from "lucide-react";

type ApiStatus = "checking" | "online" | "offline";

const apiBaseUrl = (
  import.meta.env.VITE_API_BASE_URL || "http://localhost:8000"
).replace(/\/+$/, "");

export function App() {
  const [apiStatus, setApiStatus] = useState<ApiStatus>("checking");

  useEffect(() => {
    const controller = new AbortController();

    fetch(`${apiBaseUrl}/health`, { signal: controller.signal })
      .then((response) => {
        if (!response.ok) {
          throw new Error("Health check failed");
        }
        return response.json();
      })
      .then((health: { status?: string }) => {
        setApiStatus(health.status === "ok" ? "online" : "offline");
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          setApiStatus("offline");
        }
      });

    return () => controller.abort();
  }, []);

  const statusLabel = {
    checking: "Checking API",
    online: "API connected",
    offline: "API unavailable",
  }[apiStatus];

  const StatusIcon = {
    checking: Activity,
    online: CircleCheck,
    offline: CircleX,
  }[apiStatus];

  return (
    <main className="flex min-h-screen items-center justify-center bg-slate-950 px-6 py-16 text-slate-100">
      <section className="w-full max-w-2xl rounded-3xl border border-slate-800 bg-slate-900 p-8 shadow-2xl sm:p-12">
        <div className="mb-10 flex items-center gap-3 text-sky-300">
          <Github aria-hidden="true" size={28} />
          <span className="text-sm font-semibold uppercase tracking-[0.2em]">
            Open-source issue triage
          </span>
        </div>
        <h1 className="text-4xl font-bold tracking-tight sm:text-5xl">
          HawkEye-git
        </h1>
        <p className="mt-4 max-w-xl text-lg leading-8 text-slate-300">
          A foundation for transparent, human-approved GitHub issue triage.
        </p>
        <div
          aria-live="polite"
          className="mt-10 flex items-center gap-3 rounded-xl border border-slate-700 bg-slate-950/60 px-4 py-3"
        >
          <StatusIcon
            aria-hidden="true"
            className={
              apiStatus === "online"
                ? "text-emerald-400"
                : apiStatus === "offline"
                  ? "text-rose-400"
                  : "animate-pulse text-sky-300"
            }
            size={20}
          />
          <span className="font-medium">{statusLabel}</span>
          <span className="ml-auto font-mono text-sm text-slate-400">
            GET /health
          </span>
        </div>
      </section>
    </main>
  );
}
