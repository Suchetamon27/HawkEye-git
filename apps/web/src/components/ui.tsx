import type { ReactNode } from "react";

export function Card({ title, badge, children, className = "" }: { title: string; badge?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section aria-label={title} className={`glass-panel rounded-2xl p-4 ${className}`}>
      <header className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-[11px] font-semibold uppercase tracking-[0.16em] text-muted">{title}</h3>
        {badge}
      </header>
      {children}
    </section>
  );
}

const TONES = {
  accent: "border-accent/40 bg-accent/10 text-accent",
  amber: "border-warn/40 bg-warn/10 text-warn",
  red: "border-danger/40 bg-danger/10 text-danger",
  neutral: "border-line bg-raised/70 text-muted",
  sky: "border-info/40 bg-info/10 text-info",
} as const;

export type Tone = keyof typeof TONES;

export function Pill({ tone = "neutral", children, title }: { tone?: Tone; children: ReactNode; title?: string }) {
  return (
    <span title={title} className={`inline-flex items-center gap-1 whitespace-nowrap rounded-full border px-2 py-0.5 text-[11px] font-medium ${TONES[tone]}`}>
      {children}
    </span>
  );
}

export function PageHeader({ title, description, actions }: { title: string; description: string; actions?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-3">
      <div>
        <h2 className="text-xl font-semibold tracking-tight">{title}</h2>
        <p className="mt-1 max-w-3xl text-sm text-muted">{description}</p>
      </div>
      {actions}
    </div>
  );
}

export function EmptyState({ children }: { children: ReactNode }) {
  return <div className="glass-panel rounded-2xl border-dashed p-8 text-center text-sm text-muted">{children}</div>;
}

export function StatCard({
  label,
  value,
  sub,
  tone,
  onClick,
}: {
  label: string;
  value: string | number;
  sub?: string;
  tone?: "accent" | "amber" | "red";
  onClick?: () => void;
}) {
  const colour = tone === "accent" ? "text-accent" : tone === "amber" ? "text-warn" : tone === "red" ? "text-danger" : "";
  const inner = (
    <>
      <p className="text-xs text-muted">{label}</p>
      <p className={`font-mono text-2xl tracking-tight ${colour}`}>{value}</p>
      {sub && <p className="text-[11px] text-muted">{sub}</p>}
    </>
  );
  const cls = "glass-panel rounded-2xl p-4 text-left";
  return onClick ? (
    <button type="button" onClick={onClick} className={`${cls} hover:border-accent/50`}>
      {inner}
    </button>
  ) : (
    <div className={cls}>{inner}</div>
  );
}

export const inputCls =
  "w-full rounded-xl border border-line/80 bg-canvas/70 px-3 py-2 text-sm placeholder:text-muted/60 focus:border-accent/60 focus:outline-none";

export const tableWrapCls = "glass-panel overflow-hidden rounded-2xl";
export const tableCls = "w-full min-w-[40rem] text-left text-sm";
export const thCls = "px-3 py-2 text-[11px] font-medium uppercase tracking-[0.12em] text-muted";
export const tdCls = "px-3 py-2.5 align-top";

export const URGENCY_TONE: Record<string, Tone> = { critical: "red", high: "amber", medium: "sky", low: "neutral" };

export const fmt = (x: number, digits = 3) => x.toFixed(digits);
export const pct = (x: number, digits = 1) => `${(x * 100).toFixed(digits)}%`;
