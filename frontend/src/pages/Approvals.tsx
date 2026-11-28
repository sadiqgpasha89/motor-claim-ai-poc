import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api, money, words, type J } from "../api";
import { Chip, Empty, ErrorBox, Panel, Spinner, TierChip } from "../components/ui";

export default function Approvals() {
  const { data, error } = useQuery({ queryKey: ["approvals"], queryFn: () => api<J[]>("/approvals/queue") });
  return (
    <div className="space-y-5">
      <header><h1 className="text-3xl font-semibold">Approvals</h1><p className="text-mute">Settlements waiting for a decision. Authority depends on the amount and the claim's risk; the person who prepared a settlement can't approve it.</p></header>
      <ErrorBox error={error} />
      {!data ? <Spinner /> : data.length === 0 ? <Panel><Empty title="No settlements waiting" /></Panel> : (
        <Panel><div className="overflow-x-auto"><table className="w-full text-sm">
          <thead><tr><th className="th">Claim</th><th className="th">Routing</th><th className="th">Needs</th><th className="th text-right">Net payable</th><th className="th">You</th><th className="th" /></tr></thead>
          <tbody>{data.map((a) => (
            <tr key={a.settlement_id}>
              <td className="td"><b>{a.claim_number}</b><div className="text-mute text-xs">{a.vehicle} · {a.holder_name}</div></td>
              <td className="td"><TierChip tier={a.risk_tier} />{a.is_total_loss && <div className="mt-1"><Chip tone="bad">Total loss</Chip></div>}</td>
              <td className="td">{words(a.required_role)}<ul className="text-xs text-mute mt-1">{a.escalation_reasons.slice(0, 2).map((r: string) => <li key={r}>{r}</li>)}</ul></td>
              <td className="td num text-right font-semibold">{money(a.net_payable_inr)}<div className="text-xs text-mute font-normal">{words(a.pathway)}</div></td>
              <td className="td">{a.can_decide ? <Chip tone="ok">Can decide</Chip> : <span className="text-xs text-mute">{a.blocked_reason}</span>}</td>
              <td className="td text-right"><Link className="btn-ghost" to={`/claims/${a.claim_id}`}>Review</Link></td>
            </tr>))}</tbody>
        </table></div></Panel>
      )}
    </div>
  );
}
