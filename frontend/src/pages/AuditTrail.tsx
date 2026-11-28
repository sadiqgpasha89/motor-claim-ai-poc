import { useQuery } from "@tanstack/react-query";
import { api, when, type J } from "../api";
import { Chip, ErrorBox, Panel, Spinner } from "../components/ui";

export default function AuditTrail() {
  const log = useQuery({ queryKey: ["audit"], queryFn: () => api<J[]>("/audit?limit=150") });
  const ver = useQuery({ queryKey: ["audit-verify"], queryFn: () => api<J>("/audit/verify") });
  return (
    <div className="space-y-5">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div><h1 className="text-3xl font-semibold">Audit trail</h1><p className="text-mute">Every action is chained to the one before it. Editing a past entry breaks every hash after it.</p></div>
        {ver.data && (ver.data.valid
          ? <Chip tone="ok">Chain intact · {ver.data.checked} events verified</Chip>
          : <Chip tone="bad">Chain broken at event {ver.data.broken_at_seq}</Chip>)}
      </header>
      <ErrorBox error={log.error ?? ver.error} />
      {!log.data ? <Spinner /> : (
        <Panel><div className="overflow-x-auto"><table className="w-full text-sm">
          <thead><tr><th className="th">#</th><th className="th">When</th><th className="th">Actor</th><th className="th">Action</th><th className="th">Detail</th><th className="th">Hash</th></tr></thead>
          <tbody>{log.data.map((e) => (
            <tr key={e.seq}><td className="td num">{e.seq}</td><td className="td whitespace-nowrap">{when(e.created_at)}</td><td className="td text-xs">{e.actor.length > 20 ? e.actor.slice(0, 8) + "…" : e.actor}</td>
              <td className="td font-medium">{e.action}</td><td className="td text-xs text-mute max-w-md truncate" title={JSON.stringify(e.payload)}>{JSON.stringify(e.payload)}</td>
              <td className="td font-mono text-xs text-mute">{e.hash.slice(0, 10)}</td></tr>))}</tbody>
        </table></div></Panel>
      )}
    </div>
  );
}
