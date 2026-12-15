import type { ReactNode } from "react";

export function Card({ title, badge, children, className = "" }: { title: string; badge?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section aria-label={title} className={`rounded-lg border border-line bg-panel p-4 ${className}`}>
      <header className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-[11px] font-semibold uppercase tracking-[0.14em] text-muted">{title}</h3>
        {badge}
      </header>
      {children}
    </section>
  );
}

const TONES = {
  accent: "border-accent/40 bg-accent/10 text-accent",
  amber: "border-amber-400/40 bg-amber-400/10 text-amber-300",
  red: "border-red-400/40 bg-red-400/10 text-red-300",
  neutral: "border-line bg-raised text-muted",
  sky: "border-sky-400/40 bg-sky-400/10 text-sky-300",
} as const;

export type Tone = keyof typeof TONES;

export function Pill({ tone = "neutral", children, title }: { tone?: Tone; children: ReactNode; title?: string }) {
  return (
    <span title={title} className={`inline-flex items-center gap-1 whitespace-nowrap rounded-full border px-2 py-0.5 text-[11px] font-medium ${TONES[tone]}`}>
      {children}
    </span>
  );
}

export const URGENCY_TONE: Record<string, Tone> = { critical: "red", high: "amber", medium: "sky", low: "neutral" };

export const fmt = (x: number, digits = 3) => x.toFixed(digits);
export const pct = (x: number, digits = 1) => `${(x * 100).toFixed(digits)}%`;
