import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api, day, words, type J } from "../api";
import { Empty, ErrorBox, Panel, Spinner, TierChip } from "../components/ui";

export default function Tasks() {
  const { data, error } = useQuery({ queryKey: ["tasks"], queryFn: () => api<J[]>("/tasks") });
  return (
    <div className="space-y-5">
      <header><h1 className="text-3xl font-semibold">My work</h1><p className="text-mute">Surveys, investigations and reviews assigned to your role.</p></header>
      <ErrorBox error={error} />
      {!data ? <Spinner /> : data.length === 0 ? <Panel><Empty title="You're clear" hint="New tasks appear when an agent routes a claim to your role." /></Panel> : (
        <ul className="grid gap-3">
          {data.map((t) => (
            <li key={t.id} className="panel p-4 flex flex-wrap items-start gap-4 justify-between">
              <div className="max-w-2xl">
                <div className="flex items-center gap-2 mb-1"><b>{words(t.kind)}</b><TierChip tier={t.risk_tier} /></div>
                <p>{t.reason}</p>
                <p className="text-mute text-sm mt-1">{t.claim_number} · {t.vehicle}{t.due_at ? ` · due ${day(t.due_at)}` : ""}</p>
              </div>
              <Link className="btn-primary" to={`/claims/${t.claim_id}`}>Open claim</Link>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
