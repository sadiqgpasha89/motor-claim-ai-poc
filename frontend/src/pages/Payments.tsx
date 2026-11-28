import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api, money, when, type J } from "../api";
import { useAuth } from "../auth";
import { Chip, Empty, ErrorBox, Panel, Spinner } from "../components/ui";

export default function Payments() {
  const { user } = useAuth();
  const qc = useQueryClient();
  const { data, error } = useQuery({ queryKey: ["payments"], queryFn: () => api<J>("/payments") });
  const act = useMutation({
    mutationFn: (a: { kind: "release" | "reconcile"; id: string }) =>
      a.kind === "release"
        ? api(`/claims/${a.id}/payments`, { method: "POST", idem: `rel-${a.id}` })
        : api(`/payments/${a.id}/reconcile`, { method: "POST" }),
    onSuccess: () => { void qc.invalidateQueries(); },
  });
  const finance = user!.role === "finance_approver";
  if (!data) return error ? <ErrorBox error={error} /> : <Spinner />;
  return (
    <div className="space-y-6">
      <header><h1 className="text-3xl font-semibold">Payments</h1><p className="text-mute">Only finance releases money. Each release carries an idempotency key, so a retry can never pay twice.</p></header>
      <ErrorBox error={act.error} />
      <Panel title="Approved, awaiting release">
        {data.awaiting_release.length === 0 ? <Empty title="Nothing to release" /> : (
          <table className="w-full text-sm"><tbody>{data.awaiting_release.map((w: J) => (
            <tr key={w.claim_id}><td className="td"><Link className="font-semibold text-brand" to={`/claims/${w.claim_id}`}>{w.claim_number}</Link> <span className="text-mute">{w.holder_name}</span></td>
              <td className="td num text-right font-semibold">{money(w.net_payable_inr, true)}</td>
              <td className="td text-right">{finance && <button className="btn-primary" disabled={act.isPending} onClick={() => act.mutate({ kind: "release", id: w.claim_id })}>Release payment</button>}</td></tr>))}</tbody></table>
        )}
      </Panel>
      <Panel title="Payment ledger">
        {data.payments.length === 0 ? <Empty title="No payments yet" /> : (
          <div className="overflow-x-auto"><table className="w-full text-sm">
            <thead><tr><th className="th">Claim</th><th className="th">Payee</th><th className="th">Mode</th><th className="th">Initiated</th><th className="th">Status</th><th className="th text-right">Amount</th><th className="th" /></tr></thead>
            <tbody>{data.payments.map((p: J) => (
              <tr key={p.id}><td className="td"><Link className="font-semibold text-brand" to={`/claims/${p.claim_id}`}>{p.claim_number}</Link></td><td className="td">{p.payee}</td><td className="td">{p.mode}</td><td className="td">{when(p.created_at)}</td>
                <td className="td"><Chip tone={p.status === "reconciled" ? "ok" : "info"}>{p.status === "reconciled" ? `Reconciled ${p.utr}` : "In flight"}</Chip></td>
                <td className="td num text-right font-semibold">{money(p.amount_inr, true)}</td>
                <td className="td text-right">{finance && p.status === "initiated" && <button className="btn-ghost" disabled={act.isPending} onClick={() => act.mutate({ kind: "reconcile", id: p.id })}>Confirm bank credit</button>}</td></tr>))}</tbody>
          </table></div>
        )}
      </Panel>
    </div>
  );
}
