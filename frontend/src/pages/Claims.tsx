import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, day, money, words, type J } from "../api";
import { useAuth } from "../auth";
import { Empty, ErrorBox, Panel, SlaChip, Spinner, StatusChip, TierChip } from "../components/ui";

const STATUSES = ["", "SUBMITTED", "CLARIFICATION_REQUESTED", "SURVEY_REQUIRED", "INVESTIGATION_REQUIRED", "HUMAN_REVIEW", "SETTLEMENT_PENDING_APPROVAL", "APPROVED", "PAYMENT_PENDING", "CLOSED", "DECLINED"];

const GROUPS = ["Fast-track", "Glass", "Collision", "Natural calamity", "Vandalism", "Overturning", "Flood", "Fire", "Theft", "Total loss", "EV", "Fraud signals", "Estimate checks", "Coverage"];

export default function Claims() {
  const { user } = useAuth();
  const [sp, setSp] = useSearchParams();
  const [q, setQ] = useState("");
  const status = sp.get("status") ?? "";
  const tier = sp.get("tier") ?? "";
  const group = sp.get("group") ?? "";
  const internal = !["policyholder", "garage"].includes(user!.role);
  const { data, error } = useQuery({
    queryKey: ["claims", status, tier, group, q],
    queryFn: () => api<J>(`/claims?${new URLSearchParams({ ...(status && { status }), ...(tier && { tier }), ...(group && { group }), limit: "200", ...(q && { q }) })}`),
  });
  const set = (k: string, v: string) => { const n = new URLSearchParams(sp); v ? n.set(k, v) : n.delete(k); setSp(n); };

  return (
    <div className="space-y-5">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div><h1 className="text-3xl font-semibold">{internal ? "Claims" : "Your claims"}</h1><p className="text-mute">{data ? `${data.total} found${group ? ` in ${group}` : ""}` : ""}</p></div>
        {["policyholder", "fnol_executive", "claims_handler", "admin"].includes(user!.role) && <Link to="/claims/new" className="btn-primary">Report a claim</Link>}
      </header>
      <div className="flex flex-wrap gap-3">
        <div><label className="label" htmlFor="q">Search</label><input id="q" className="field w-64" placeholder="Claim no., vehicle, name, use case" value={q} onChange={(e) => setQ(e.target.value)} /></div>
        <div><label className="label" htmlFor="s">Status</label>
          <select id="s" className="field w-60" value={status} onChange={(e) => set("status", e.target.value)}>{STATUSES.map((s) => <option key={s} value={s}>{s ? words(s) : "All statuses"}</option>)}</select></div>
        {internal && <div><label className="label" htmlFor="g">Use case</label>
          <select id="g" className="field w-48" value={group} onChange={(e) => set("group", e.target.value)}><option value="">All use cases</option>{GROUPS.map((g) => <option key={g} value={g}>{g}</option>)}</select></div>}
        {internal && <div><label className="label" htmlFor="t">Risk</label>
          <select id="t" className="field w-40" value={tier} onChange={(e) => set("tier", e.target.value)}><option value="">All</option><option value="LOW">Low</option><option value="MEDIUM">Medium</option><option value="HIGH">High</option></select></div>}
      </div>
      <ErrorBox error={error} />
      {!data ? <Spinner /> : data.items.length === 0 ? <Panel><Empty title="No claims match" hint="Clear a filter or report a new claim." /></Panel> : (
        <Panel>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead><tr><th className="th">Claim</th><th className="th">Vehicle</th><th className="th">Loss</th><th className="th">Status</th>{internal && <th className="th">Routing</th>}<th className="th">Deadline</th><th className="th text-right">Estimate</th></tr></thead>
              <tbody>
                {data.items.map((c: J) => (
                  <tr key={c.id} className="hover:bg-brand-soft/40">
                    <td className="td"><Link className="font-semibold text-brand hover:underline" to={`/claims/${c.id}`}>{c.claim_number}</Link><div className="text-mute text-xs">{day(c.reported_at)}</div>{c.use_case && <div className="text-xs mt-0.5 max-w-[220px]">{c.use_case}</div>}</td>
                    <td className="td">{c.vehicle}<div className="text-mute text-xs num">{c.vehicle_reg} · {c.holder_name}</div></td>
                    <td className="td">{words(c.loss_type)}</td>
                    <td className="td"><StatusChip status={c.status} /></td>
                    {internal && <td className="td"><TierChip tier={c.risk_tier} />{Number(c.fraud_score) >= 0.3 && <div className="text-xs text-amber mt-1">Fraud watch {c.fraud_score}</div>}</td>}
                    <td className="td"><SlaChip sla={c.sla} /></td>
                    <td className="td num text-right">{money(c.estimated_loss_inr)}{c.net_payable_inr && <div className="text-xs text-mute">Net {money(c.net_payable_inr)}</div>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
      )}
    </div>
  );
}
