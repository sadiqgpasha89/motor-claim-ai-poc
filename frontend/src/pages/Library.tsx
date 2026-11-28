import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api, words, type J } from "../api";
import { Chip, ErrorBox, Panel, Spinner, StatusChip, TierChip } from "../components/ui";

const BLURB: Record<string, string> = {
  "Fast-track": "Low-risk, covered, small claims that can be approved and paid without a person.",
  Glass: "Windscreen and glass claims, usually quick but not always automatic.",
  Collision: "Everyday accident claims with survey, estimate checks and maker-checker approval.",
  "Natural calamity": "Storms, hail and falling objects.",
  Vandalism: "Malicious damage, where an FIR is required.",
  Overturning: "Roll-overs, including injury and declined cases.",
  Flood: "Water damage and total loss.",
  Fire: "Fire losses with mandatory survey.",
  Theft: "Vehicle theft, SIU investigation and outcomes.",
  "Total loss": "Constructive total loss settled against insured value.",
  EV: "Electric vehicles: high-voltage battery rules and certified garages.",
  "Fraud signals": "Advisory signals that route to a person but can never reject a claim.",
  "Estimate checks": "Garage quotes compared line by line with the rate card.",
  Coverage: "Expired policies, licence and alcohol exclusions, missing documents.",
};

export default function Library() {
  const { data, error } = useQuery({ queryKey: ["library"], queryFn: () => api<J[]>("/reference/use-cases") });
  const [q, setQ] = useState("");
  const total = data?.reduce((n, g) => n + g.items.length, 0) ?? 0;
  const ORDER = Object.keys(BLURB);
  const groups = useMemo(() => [...(data ?? [])].sort((a, b) => ORDER.indexOf(a.group) - ORDER.indexOf(b.group)).map((g) => ({ ...g, items: g.items.filter((i: J) => !q || `${i.title} ${i.claim_number} ${i.vehicle}`.toLowerCase().includes(q.toLowerCase())) })).filter((g) => g.items.length), [data, q, ORDER.length]);
  if (error) return <ErrorBox error={error} />;
  if (!data) return <Spinner />;
  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div><h1 className="text-3xl font-semibold">Use-case library</h1><p className="text-mute max-w-2xl">{total} synthetic scenarios, each replayed through the real agent pipeline. Open any one to see how it was routed and where it stands now.</p></div>
        <div><label className="label" htmlFor="lq">Filter</label><input id="lq" className="field w-64" placeholder="Search use cases" value={q} onChange={(e) => setQ(e.target.value)} /></div>
      </header>
      {groups.length === 0 && <Panel><p className="p-6 text-mute">No use case matches “{q}”.</p></Panel>}
      {groups.map((g) => (
        <Panel key={g.group} title={<span>{g.group} <span className="text-mute font-normal">· {g.items.length}</span></span>} action={<Link className="text-sm text-brand hover:underline" to={`/claims?group=${encodeURIComponent(g.group)}`}>View as list</Link>}>
          {BLURB[g.group] && <p className="px-4 pt-3 text-sm text-mute">{BLURB[g.group]}</p>}
          <ul className="grid sm:grid-cols-2 xl:grid-cols-3 gap-3 p-4">
            {g.items.map((i: J) => (
              <li key={i.id}>
                <Link to={`/claims/${i.id}`} className="block h-full rounded-md border border-line p-3 hover:border-brand hover:bg-brand-soft/40 focus-visible:outline focus-visible:outline-2 focus-visible:outline-brand">
                  <div className="font-medium leading-snug">{i.title}</div>
                  <div className="text-xs text-mute mt-1">{i.claim_number} · {i.vehicle} · {words(i.loss_type)}</div>
                  <div className="flex flex-wrap gap-1.5 mt-2"><StatusChip status={i.status} />{i.risk_tier && <TierChip tier={i.risk_tier} />}</div>
                </Link>
              </li>
            ))}
          </ul>
        </Panel>
      ))}
      <p className="text-xs text-mute"><Chip>Synthetic data</Chip> Vehicles, people, FIR numbers and photos are invented for this demo.</p>
    </div>
  );
}
