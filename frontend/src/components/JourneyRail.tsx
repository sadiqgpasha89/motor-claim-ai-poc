import { words } from "../api";

const NODES = ["Reported", "Registered", "Documents", "Triage", "Route", "Assessment", "Estimate", "Approval", "Approved", "Payment", "Reconciled", "Closed"];
const INDEX: Record<string, number> = {
  SUBMITTED: 0, REGISTERED: 1, VALIDATION: 2, CLARIFICATION_REQUESTED: 2, TRIAGE: 3, FAST_TRACK: 4, SURVEY_REQUIRED: 4,
  INVESTIGATION_REQUIRED: 4, HUMAN_REVIEW: 4, ASSESSMENT: 5, ESTIMATE_VALIDATION: 6, SETTLEMENT_PENDING_APPROVAL: 7,
  APPROVED: 8, PAYMENT_PENDING: 9, PAYMENT_RECONCILIATION: 10, CLOSED: 11, DECLINED: 7,
};
const ROUTE_LABEL: Record<string, string> = {
  FAST_TRACK: "Fast-track", SURVEY_REQUIRED: "Survey", INVESTIGATION_REQUIRED: "Investigation", HUMAN_REVIEW: "Human review",
};

/** The claim's route through the 15-state workflow, lit up to where it is now. */
export default function JourneyRail({ status }: { status: string }) {
  const at = INDEX[status] ?? 0;
  const declined = status === "DECLINED";
  const paused = status === "CLARIFICATION_REQUESTED";
  const pct = (at / (NODES.length - 1)) * 100;
  return (
    <div className="overflow-x-auto" aria-label={`Claim progress: ${words(status)}`}>
      <div className="relative min-w-[760px] px-4 pt-3 pb-1">
        <div className="absolute left-8 right-8 top-[21px] h-[3px] bg-line rounded" />
        <div className="absolute left-8 top-[21px] h-[3px] rounded bg-brand rail-lit" style={{ width: `calc((100% - 4rem) * ${pct / 100})`, background: declined ? "#B3261E" : paused ? "#B26F00" : undefined }} />
        <ol className="relative grid" style={{ gridTemplateColumns: `repeat(${NODES.length}, 1fr)` }}>
          {NODES.map((n, i) => {
            const done = i < at || status === "CLOSED";
            const cur = i === at && status !== "CLOSED";
            const label = i === 4 && at >= 4 ? ROUTE_LABEL[status] ?? "Routed" : n;
            return (
              <li key={n} className="flex flex-col items-center gap-1.5 text-center" aria-current={cur ? "step" : undefined}>
                <span className={`h-[14px] w-[14px] rounded-full border-2 mt-[8px] ${done ? "bg-brand border-brand" : cur ? `bg-paper ${declined ? "border-bad" : paused ? "border-amber" : "border-brand"} ring-4 ${declined ? "ring-bad-soft" : paused ? "ring-amber-soft" : "ring-brand-soft"}` : "bg-paper border-line"}`} />
                <span className={`text-[11.5px] leading-tight ${cur ? "font-bold" : done ? "text-ink" : "text-mute"}`}>{cur && declined ? "Declined" : label}</span>
              </li>
            );
          })}
        </ol>
      </div>
    </div>
  );
}
