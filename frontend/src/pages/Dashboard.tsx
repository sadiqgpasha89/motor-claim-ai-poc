import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api, money, words, type J } from "../api";
import { Bar, Empty, ErrorBox, Panel, Spinner } from "../components/ui";

const TIER_TONE: Record<string, string> = { LOW: "bg-ok", MEDIUM: "bg-[#D98E04]", HIGH: "bg-bad", UNTRIAGED: "bg-line" };

function Figure({ label, value, note, to }: { label: string; value: string; note?: string; to?: string }) {
  const inner = (
    <div className="px-4 py-3">
      <div className="text-mute text-[13px]">{label}</div>
      <div className="font-serif text-[32px] leading-tight num">{value}</div>
      {note && <div className="text-[12.5px] text-mute">{note}</div>}
    </div>
  );
  return to ? <Link to={to} className="block hover:bg-brand-soft/50">{inner}</Link> : inner;
}

function Trend({ data }: { data: J[] }) {
  const max = Math.max(1, ...data.map((d) => d.count));
  const w = 520, h = 90, step = w / (data.length - 1);
  const pts = data.map((d, i) => `${i * step},${h - 8 - (d.count / max) * (h - 24)}`).join(" ");
  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="w-full h-24" role="img" aria-label="Claims reported per day, last 14 days">
      <polyline points={pts} fill="none" stroke="#2E3A8C" strokeWidth="2" strokeLinejoin="round" />
      {data.map((d, i) => <circle key={d.date} cx={i * step} cy={h - 8 - (d.count / max) * (h - 24)} r="3" fill="#2E3A8C"><title>{`${d.date}: ${d.count}`}</title></circle>)}
    </svg>
  );
}

export default function Dashboard() {
  const { data: k, error } = useQuery({ queryKey: ["kpis"], queryFn: () => api<J>("/dashboard/kpis") });
  const { data: lib } = useQuery({ queryKey: ["library"], queryFn: () => api<J[]>("/reference/use-cases") });
  if (error) return <ErrorBox error={error} />;
  if (!k) return <Spinner />;
  const tierTotal = k.by_tier.reduce((a: number, t: J) => a + t.count, 0) || 1;
  const maxStatus = Math.max(1, ...k.by_status.map((s: J) => s.count));
  const slaRisk = k.sla.at_risk + k.sla.breached;

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-3xl font-semibold">Claims desk</h1>
        <p className="text-mute">What needs a person right now, and how the agents are doing.</p>
      </header>

      <div className="panel grid grid-cols-2 lg:grid-cols-5 divide-x divide-line [&>*]:border-b lg:[&>*]:border-b-0 [&>*]:border-line">
        <Figure label="Open claims" value={String(k.totals.open)} note={`${k.totals.closed} closed, ${k.totals.declined} declined`} to="/claims" />
        <Figure label="Awaiting approval" value={money(k.money.pending_approval_inr)} note={`${k.totals.awaiting_approval} settlements`} to="/approvals" />
        <Figure label="Straight-through rate" value={k.stp_rate === null ? "—" : `${Math.round(k.stp_rate * 100)}%`} note="approved with no human touch" />
        <Figure label="Deadlines at risk" value={String(slaRisk)} note={`${k.sla.breached} overdue, ${k.sla.paused} paused`} to="/claims" />
        <Figure label="Paid out" value={money(k.money.paid_inr)} note={`${money(k.money.in_flight_inr)} in flight`} to="/payments" />
      </div>

      {lib && lib.length > 0 && (
        <Panel title={`Explore ${lib.reduce((n: number, g: J) => n + g.items.length, 0)} use cases`} action={<Link to="/library" className="text-sm text-brand hover:underline">Open the library</Link>}>
          <div className="p-4 flex flex-wrap gap-2">
            {lib.map((g: J) => (
              <Link key={g.group} to={`/claims?group=${encodeURIComponent(g.group)}`} className="rounded-full border border-line px-3 py-1.5 text-sm hover:border-brand hover:bg-brand-soft/50">
                {g.group} <span className="text-mute">{g.items.length}</span>
              </Link>
            ))}
          </div>
        </Panel>
      )}

      <div className="grid lg:grid-cols-3 gap-6">
        <Panel title="Where claims are" className="lg:col-span-2">
          <ul className="p-4 space-y-2.5">
            {k.by_status.map((s: J) => (
              <li key={s.status} className="grid grid-cols-[210px_1fr_28px] items-center gap-3">
                <Link to={`/claims?status=${s.status}`} className="hover:underline">{words(s.status)}</Link>
                <Bar value={s.count} max={maxStatus} />
                <span className="num text-right font-semibold">{s.count}</span>
              </li>
            ))}
          </ul>
        </Panel>
        <div className="space-y-6">
          <Panel title="Risk routing">
            <div className="p-4">
              <div className="flex h-4 rounded overflow-hidden" role="img" aria-label="Claims by risk tier">
                {k.by_tier.map((t: J) => <div key={t.tier} className={TIER_TONE[t.tier]} style={{ width: `${(t.count / tierTotal) * 100}%` }} title={`${t.tier}: ${t.count}`} />)}
              </div>
              <ul className="mt-3 space-y-1">
                {k.by_tier.map((t: J) => (
                  <li key={t.tier} className="flex items-center gap-2"><span className={`h-2.5 w-2.5 rounded-sm ${TIER_TONE[t.tier]}`} />{words(t.tier)}<span className="ml-auto num font-semibold">{t.count}</span></li>
                ))}
              </ul>
            </div>
          </Panel>
          <Panel title="Reported, last 14 days"><div className="p-4"><Trend data={k.trend} /></div></Panel>
        </div>
      </div>

      <div className="grid lg:grid-cols-3 gap-6">
        <Panel title="Waiting on people">
          {k.open_tasks.length === 0 && k.pending_by_authority.length === 0 ? <Empty title="Nothing waiting" /> : (
            <ul className="p-4 space-y-2">
              {k.open_tasks.map((t: J) => <li key={t.kind} className="flex justify-between"><span>{words(t.kind)}</span><b className="num">{t.count}</b></li>)}
              {k.pending_by_authority.map((t: J) => <li key={t.role} className="flex justify-between"><span>Approval by {words(t.role).toLowerCase()}</span><b className="num">{t.count}</b></li>)}
              <li className="flex justify-between text-mute pt-2 border-t border-line"><span>Fraud watch (advisory)</span><b className="num">{k.totals.fraud_watch}</b></li>
            </ul>
          )}
        </Panel>
        <Panel title="How the agents are doing" className="lg:col-span-2">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead><tr><th className="th">Agent</th><th className="th text-right">Runs</th><th className="th text-right">Avg ms</th><th className="th text-right">Flagged</th><th className="th text-right">Needed a person</th></tr></thead>
              <tbody>
                {k.agents.map((a: J) => (
                  <tr key={a.agent}><td className="td font-medium">{words(a.agent)}</td><td className="td num text-right">{a.runs}</td><td className="td num text-right">{a.avg_latency_ms}</td>
                    <td className="td num text-right">{Math.round(a.warn_rate * 100)}%</td><td className="td num text-right">{Math.round(a.human_rate * 100)}%</td></tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
      </div>
    </div>
  );
}
