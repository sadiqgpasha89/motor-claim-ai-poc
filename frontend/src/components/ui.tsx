import type { ReactNode } from "react";
import { words, type J } from "../api";

const TONES: Record<string, string> = {
  ok: "bg-ok-soft text-ok",
  warn: "bg-amber-soft text-amber",
  bad: "bg-bad-soft text-bad",
  info: "bg-brand-soft text-brand",
  mute: "bg-ground text-mute border border-line",
};

export function Chip({ tone = "mute", children, title }: { tone?: keyof typeof TONES | string; children: ReactNode; title?: string }) {
  return <span title={title} className={`chip ${TONES[tone] ?? TONES.mute}`}>{children}</span>;
}

const STATUS_TONE: Record<string, string> = {
  CLOSED: "ok", APPROVED: "ok", PAYMENT_PENDING: "info", PAYMENT_RECONCILIATION: "info", DECLINED: "bad",
  CLARIFICATION_REQUESTED: "warn", HUMAN_REVIEW: "warn", INVESTIGATION_REQUIRED: "bad", SURVEY_REQUIRED: "warn",
  SETTLEMENT_PENDING_APPROVAL: "info", FAST_TRACK: "ok",
};
export const StatusChip = ({ status }: { status: string }) => <Chip tone={STATUS_TONE[status] ?? "mute"}>{words(status)}</Chip>;

export const TierChip = ({ tier }: { tier?: string | null }) =>
  tier ? <Chip tone={tier === "HIGH" ? "bad" : tier === "MEDIUM" ? "warn" : "ok"}>{words(tier)} risk</Chip> : <Chip>Not triaged</Chip>;

export function SlaChip({ sla }: { sla?: J }) {
  if (!sla) return null;
  const tone = sla.status === "breached" ? "bad" : sla.status === "at_risk" ? "warn" : sla.status === "on_track" ? "ok" : "mute";
  const left = sla.hours_remaining;
  const txt =
    sla.status === "breached" ? `Overdue ${Math.abs(Math.round(left / 24))}d`
    : sla.status === "paused" ? "Clock paused"
    : sla.status === "closed" ? "Done"
    : left !== null && left < 48 ? `${Math.max(0, Math.round(left))}h left` : `${Math.round(left / 24)}d left`;
  return <Chip tone={tone} title={sla.label}>{txt}</Chip>;
}

export function Panel({ title, action, children, className = "" }: { title?: ReactNode; action?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={`panel ${className}`}>
      {title && <div className="panel-h"><h3>{title}</h3>{action}</div>}
      {children}
    </section>
  );
}

export const Empty = ({ title, hint }: { title: string; hint?: string }) => (
  <div className="px-6 py-10 text-center">
    <p className="font-serif text-lg">{title}</p>
    {hint && <p className="text-mute mt-1">{hint}</p>}
  </div>
);

export const ErrorBox = ({ error }: { error: unknown }) =>
  error ? <div role="alert" className="rounded-md border border-bad/40 bg-bad-soft text-bad px-3 py-2 text-sm">{(error as Error).message}</div> : null;

export const Spinner = () => <div className="p-8 text-mute" role="status">Loading…</div>;

export function KV({ k, children }: { k: string; children: ReactNode }) {
  return (
    <div className="flex justify-between gap-4 py-1.5 border-b border-line/60 last:border-0">
      <dt className="text-mute">{k}</dt>
      <dd className="font-medium text-right num">{children}</dd>
    </div>
  );
}

export const Bar = ({ value, max, tone = "bg-brand" }: { value: number; max: number; tone?: string }) => (
  <div className="h-2 rounded-full bg-ground overflow-hidden"><div className={`h-full ${tone}`} style={{ width: `${max ? Math.max(2, (value / max) * 100) : 0}%` }} /></div>
);
