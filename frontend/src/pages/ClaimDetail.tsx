import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { Link, useParams } from "react-router-dom";
import { useToast } from "../components/Toast";
import { api, docLabel, money, when, words, type J } from "../api";
import { useAuth } from "../auth";
import { DocGallery } from "../components/DocViewer";
import JourneyRail from "../components/JourneyRail";
import { Chip, Empty, ErrorBox, KV, Panel, SlaChip, Spinner, StatusChip, TierChip } from "../components/ui";

type Tab = "overview" | "assessment" | "settlement" | "agents" | "activity";

export default function ClaimDetail() {
  const { id } = useParams();
  const { user } = useAuth();
  const qc = useQueryClient();
  const [tab, setTab] = useState<Tab>("overview");
  const { data: c, error } = useQuery({ queryKey: ["claim", id], queryFn: () => api<J>(`/claims/${id}`) });
  const internal = !["policyholder", "garage"].includes(user!.role);

  const toast = useToast();
  const run = useMutation({
    mutationFn: (a: { path: string; json?: unknown; form?: FormData; idem?: string }) => api<J>(a.path, { method: "POST", json: a.json, form: a.form, idem: a.idem }),
    onSuccess: (data, v) => {
      qc.setQueryData(["claim", id], data);
      void qc.invalidateQueries({ predicate: (q) => q.queryKey[0] !== "claim" });
      const p = v.path;
      toast(p.endsWith("/agent/review") ? "AI review refreshed" : p.includes("/agent-actions") ? (v.json as J)?.decision === "accept" ? "Suggestion accepted and carried out" : "Suggestion dismissed"
        : p.endsWith("/info-response") ? "Thanks, your answer has been sent" : p.endsWith("/process") ? "Agent review finished" : p.includes("/documents") ? "Document added" : p.includes("/estimates") ? "Estimate submitted and checked"
        : p.includes("/decision") ? "Decision recorded" : p.includes("/adjust") ? "Amount adjusted" : p.includes("/payments") ? "Payment released"
        : p.includes("/reconcile") ? "Bank credit confirmed, claim closed" : p.includes("/resolve") ? "Task completed" : "Saved");
    },
    onError: (e: Error) => toast(e.message, "bad"),
  });

  if (error) return <ErrorBox error={error} />;
  if (!c) return <Spinner />;
  const tabs: [Tab, string][] = internal
    ? [["overview", "Overview"], ["assessment", "Damage and estimate"], ["settlement", "Settlement"], ["agents", "Agent trace"], ["activity", "Messages and audit"]]
    : [["overview", "Overview"], ["assessment", "Damage"], ["settlement", "Settlement"], ["activity", "Messages"]];
  const a = c.actions;

  return (
    <div className="space-y-5">
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <div className="flex items-center gap-3 flex-wrap"><h1 className="text-3xl font-semibold num">{c.claim_number}</h1><StatusChip status={c.status} />{internal && <TierChip tier={c.risk_tier} />}<SlaChip sla={c.sla} /></div>
          <p className="text-mute mt-1">{c.use_case && <Link to={`/claims?group=${encodeURIComponent(c.use_case_group)}`} className="text-brand font-medium hover:underline">{c.use_case} · </Link>}{c.policy.make} {c.policy.model} <span className="num">{c.vehicle_reg}</span> · {words(c.loss_type)} · {c.policy.holder_name}</p>
        </div>
        {a.can_process && <button className="btn-primary" disabled={run.isPending} onClick={() => run.mutate({ path: `/claims/${id}/process` })}>{c.status === "SUBMITTED" ? "Run agent review" : "Re-check documents"}</button>}
      </header>

      <Panel><JourneyRail status={c.status} /></Panel>
      <ErrorBox error={run.error} />

      {internal && c.summary && <p className="font-serif text-lg leading-snug max-w-4xl">{c.summary}</p>}

      <div className="grid lg:grid-cols-[1fr_340px] gap-6 items-start">
        <div className="space-y-5 min-w-0">
          <div role="tablist" className="flex gap-1 border-b border-line overflow-x-auto">
            {tabs.map(([k, l]) => (
              <button key={k} role="tab" aria-selected={tab === k} onClick={() => setTab(k)}
                className={`px-3 py-2 text-sm font-semibold whitespace-nowrap border-b-2 -mb-px ${tab === k ? "border-brand text-brand" : "border-transparent text-mute hover:text-ink"}`}>{l}</button>
            ))}
          </div>
          {tab === "overview" && <Overview c={c} internal={internal} run={(x) => run.mutate(x)} busy={run.isPending} role={user!.role} />}
          {tab === "assessment" && <Assessment c={c} internal={internal} />}
          {tab === "settlement" && <Settlement c={c} internal={internal} />}
          {tab === "agents" && <Agents c={c} />}
          {tab === "activity" && <Activity c={c} internal={internal} />}
        </div>
        <aside className="space-y-4 lg:sticky lg:top-4">
          <Actions c={c} run={(x) => run.mutate(x)} busy={run.isPending} role={user!.role} />
        </aside>
      </div>
    </div>
  );
}

/* ───────────── Overview ───────────── */
function Overview({ c, internal, run, busy, role }: { c: J; internal: boolean; run: Run; busy: boolean; role: string }) {
  return (
    <div className="space-y-5">
      {internal && <AgentPanel c={c} run={run} busy={busy} role={role} />}
      <Panel title="The claim">
        <dl className="p-4 grid sm:grid-cols-2 gap-x-8">
          <KV k="Incident">{when(c.incident_at)}</KV><KV k="Reported">{when(c.reported_at)}</KV>
          <KV k="Location">{c.location || "—"}</KV><KV k="Garage">{c.garage ? `${c.garage.name}${c.garage.network ? "" : " (non-network)"}` : "Not chosen"}</KV>
          <KV k="Policy">{c.policy.policy_number}</KV><KV k="Insured value">{money(c.policy.idv_inr)}</KV>
          <KV k="Add-ons">{Object.keys(c.policy.addons).filter((k) => c.policy.addons[k]).map(words).join(", ") || "None"}</KV><KV k="Updates in">{c.preferred_language === "hi" ? "हिन्दी" : "English"}</KV>
        </dl>
        {c.description && <p className="px-4 pb-4 text-[15px]">{c.description}</p>}
      </Panel>

      {internal && c.risk_reasons?.length > 0 && (
        <Panel title="Why it was routed this way" action={<Chip tone="mute">{words(c.path_code)}</Chip>}>
          <ul className="p-4 space-y-1.5">{c.risk_reasons.map((r: J) => <li key={r.code} className="flex gap-2"><TierDot code={r.code} /><span>{r.text}</span></li>)}</ul>
        </Panel>
      )}

      {internal && c.coverage?.findings && (
        <Panel title="Coverage check" action={<Chip tone={c.coverage.decision.startsWith("COVERED") ? "ok" : "warn"}>{c.coverage.decision === "REFER_TO_HUMAN" ? "Needs a person" : c.coverage.decision === "COVERED_BY_OVERRIDE" ? "Covered by manager override" : "Covered"}</Chip>}>
          <ul className="divide-y divide-line">
            {c.coverage.findings.map((f: J) => (
              <li key={f.code} className="px-4 py-2.5 flex gap-3">
                <span className={`mt-1.5 h-2.5 w-2.5 rounded-full shrink-0 ${f.ok ? "bg-ok" : f.blocker ? "bg-bad" : "bg-[#D98E04]"}`} aria-label={f.ok ? "Passed" : f.blocker ? "Blocks cover" : "Note"} />
                <div><div>{f.text}</div><div className="text-xs text-mute">{f.clause.clause_id} · p.{f.clause.page} · {f.clause.title}</div></div>
              </li>
            ))}
          </ul>
          {c.coverage.note && <p className="px-4 py-3 text-sm bg-amber-soft text-amber">{c.coverage.note}</p>}
        </Panel>
      )}

      {internal && c.fraud_indicators?.length > 0 && (
        <Panel title="Fraud signals (advisory only)" action={<Chip tone={Number(c.fraud_score) >= 0.65 ? "bad" : "warn"}>Score {c.fraud_score}</Chip>}>
          <ul className="divide-y divide-line">
            {c.fraud_indicators.map((f: J) => (
              <li key={f.id} className="px-4 py-3">
                <div className="flex items-center gap-2 flex-wrap"><b>{f.title}</b><Chip tone={f.severity === "high" ? "bad" : f.severity === "medium" ? "warn" : "mute"}>{words(f.severity)}</Chip>{f.status !== "open" && <Chip tone={f.status === "cleared" ? "ok" : "bad"}>{words(f.status)}</Chip>}</div>
                <p className="text-sm mt-1">{f.evidence}</p>
                <p className="text-sm text-mute"><b className="font-semibold">Innocent explanation:</b> {f.benign_explanation}</p>
                <p className="text-sm text-mute"><b className="font-semibold">Next step:</b> {f.recommended_action}</p>
              </li>
            ))}
          </ul>
          <p className="px-4 py-2.5 text-xs text-mute border-t border-line">A fraud score only routes a claim to a person. It can never reject one.</p>
        </Panel>
      )}

      <Panel title={`Documents and photos (${c.documents.length})`}>
        {c.documents.length === 0 ? <Empty title="No documents yet" hint="Upload the registration certificate, licence and photos." /> : <DocGallery claimId={c.id} docs={c.documents} />}
      </Panel>
    </div>
  );
}
const TierDot = ({ code }: { code: string }) => <span className="mt-2 h-1.5 w-1.5 rounded-full bg-mute shrink-0" aria-hidden title={code} />;

/* ───────────── Damage & estimate ───────────── */
function Assessment({ c, internal }: { c: J; internal: boolean }) {
  return (
    <div className="space-y-5">
      <Panel title="Assessed damage">
        {c.damage.length === 0 ? <Empty title="Not assessed yet" /> : (
          <div className="overflow-x-auto"><table className="w-full text-sm">
            <thead><tr><th className="th">Part</th><th className="th">Severity</th><th className="th">Fix</th><th className="th text-right">Part</th><th className="th text-right">Labour</th><th className="th text-right">Paint</th>{internal && <th className="th">Confidence</th>}</tr></thead>
            <tbody>{c.damage.map((d: J) => (
              <tr key={d.component}><td className="td font-medium">{d.label}</td><td className="td">{words(d.severity)}</td><td className="td">{words(d.action)}</td>
                <td className="td num text-right">{money(d.part_inr)}</td><td className="td num text-right">{money(d.labour_inr)}</td><td className="td num text-right">{money(d.paint_inr)}</td>
                {internal && <td className="td"><Chip tone={Number(d.confidence) < 0.6 ? "warn" : "ok"} title={d.flags.map(words).join("; ")}>{Math.round(Number(d.confidence) * 100)}%</Chip>{d.flags.includes("high_risk_component_never_cleared_from_photos") && <div className="text-xs text-amber mt-1">Never cleared from photos</div>}</td>}</tr>))}</tbody>
          </table></div>
        )}
      </Panel>
      {c.estimates.map((e: J) => (
        <Panel key={e.id} title={e.source === "garage" ? "Garage estimate, checked against the rate card" : "Rate-card benchmark"}
          action={<span className="text-sm num">Claimed {money(e.total_claimed_inr)} → approved <b>{money(e.total_approved_inr)}</b></span>}>
          <div className="overflow-x-auto"><table className="w-full text-sm">
            <thead><tr><th className="th">Line</th><th className="th">Type</th><th className="th text-right">Claimed</th><th className="th text-right">Benchmark</th><th className="th text-right">Approved</th><th className="th" /></tr></thead>
            <tbody>{e.lines.map((l: J, i: number) => (
              <tr key={i} className={l.flag ? "bg-amber-soft/50" : ""}><td className="td">{l.description}</td><td className="td">{words(l.line_type)}</td>
                <td className="td num text-right">{money(l.claimed, true)}</td><td className="td num text-right">{money(l.benchmark, true)}</td><td className="td num text-right font-semibold">{money(l.approved, true)}</td>
                <td className="td">{l.flag && <Chip tone="warn">{words(l.flag)}</Chip>}</td></tr>))}</tbody>
          </table></div>
        </Panel>
      ))}
    </div>
  );
}

/* ───────────── Settlement ledger ───────────── */
function Settlement({ c, internal }: { c: J; internal: boolean }) {
  const list = c.settlements.filter((s: J) => s.status !== "superseded");
  if (list.length === 0) return <Panel><Empty title="No settlement yet" hint="One is calculated after assessment and estimate checks." /></Panel>;
  const s = list[list.length - 1];
  const rows: [string, string, string?][] = [
    ["Assessed repair cost", s.gross_assessed_inr],
    ["Depreciation on parts", `-${s.depreciation_inr}`, s.addon_waiver_inr !== "0.00" ? `Zero-depreciation cover waived ${money(s.addon_waiver_inr)}` : undefined],
    ["Compulsory excess", `-${s.compulsory_excess_inr}`],
    ...(s.voluntary_excess_inr !== "0.00" ? [["Voluntary excess", `-${s.voluntary_excess_inr}`] as [string, string]] : []),
    ...(s.salvage_inr !== "0.00" ? [["Salvage value kept by insured", `-${s.salvage_inr}`] as [string, string]] : []),
    ...(s.manual_adjustment_inr !== "0.00" ? [["Handler adjustment", s.manual_adjustment_inr] as [string, string]] : []),
  ];
  return (
    <div className="space-y-5">
      <Panel title={s.is_total_loss ? "Total-loss settlement" : "Settlement"} action={<div className="flex gap-2"><Chip tone={s.status === "approved" ? "ok" : "info"}>{words(s.status)}</Chip>{s.auto_approved && <Chip tone="ok">Auto-approved</Chip>}</div>}>
        <div className="p-5 font-serif">
          <table className="w-full">
            <tbody>
              {rows.map(([k, v, note]) => (
                <tr key={k}><td className="py-1.5 font-sans">{k}{note && <span className="block text-xs text-ok">{note}</span>}</td><td className="py-1.5 text-right num">{Number(v) < 0 ? "−" : ""}{money(Math.abs(Number(v)), true)}</td></tr>
              ))}
              <tr className="border-t-2 border-ink"><td className="pt-3 text-xl font-semibold">Net payable</td><td className="pt-3 text-right text-3xl font-semibold num">{money(s.net_payable_inr, true)}</td></tr>
            </tbody>
          </table>
          <p className="font-sans text-sm text-mute mt-3">{words(s.pathway)} · insured value {money(s.idv_inr)} · calculated with exact decimals, never by an AI model</p>
        </div>
      </Panel>
      {internal && <>
        <Panel title="Who can approve this">
          <div className="p-4"><p>Needs <b>{words(s.required_role).toLowerCase()}</b> authority. Prepared by <span className="num">{s.maker_id.startsWith("system") ? s.maker_id : "a handler (adjusted)"}</span>.</p>
            <ul className="text-sm text-mute list-disc pl-5 mt-2">{s.escalation_reasons.map((r: string) => <li key={r}>{r}</li>)}</ul></div>
          {c.approvals.length > 0 && <ul className="border-t border-line divide-y divide-line">{c.approvals.map((a: J) => <li key={a.id} className="px-4 py-2.5"><b>{words(a.decision)}</b> by {words(a.checker_role)} · {when(a.created_at)}<div className="text-sm text-mute">{a.rationale}</div></li>)}</ul>}
        </Panel>
        <Panel title="Other outcomes considered">
          <table className="w-full text-sm"><tbody>{s.scenarios.map((x: J) => (
            <tr key={x.code} className={x.recommended ? "bg-brand-soft/50" : ""}><td className="td"><b>{x.label}</b><div className="text-xs text-mute">{x.note}</div></td><td className="td num text-right">{money(x.net_payable_inr, true)}</td></tr>))}</tbody></table>
        </Panel>
        <Panel title="Line by line">
          <div className="overflow-x-auto"><table className="w-full text-sm"><thead><tr><th className="th">Line</th><th className="th text-right">Amount</th><th className="th text-right">Depreciation</th><th className="th">Why</th></tr></thead>
            <tbody>{s.trace.filter((t: J) => t.part_code).map((t: J, i: number) => (
              <tr key={i}><td className="td">{t.description}</td><td className="td num text-right">{money(t.approved_amount_inr, true)}</td><td className="td num text-right">{money(t.applied_depreciation_inr, true)}</td><td className="td text-xs text-mute">{t.note}</td></tr>))}</tbody></table></div>
        </Panel>
      </>}
      <Panel title="Policy wording applied">
        <ul className="divide-y divide-line">{s.citations.map((q: J) => <li key={q.clause_id} className="px-4 py-2.5"><b>{q.clause_id}</b> <span className="text-mute">p.{q.page} · {q.title}</span><p className="text-sm text-mute mt-0.5">{q.excerpt}</p></li>)}</ul>
      </Panel>
      {c.payments.length > 0 && <Panel title="Payment"><ul className="divide-y divide-line">{c.payments.map((p: J) => (
        <li key={p.id} className="px-4 py-3 flex justify-between"><span>{money(p.amount_inr, true)} to {p.payee} by {p.mode}</span><Chip tone={p.status === "reconciled" ? "ok" : "info"}>{p.status === "reconciled" ? `Credited · ${p.utr}` : "On its way"}</Chip></li>))}</ul></Panel>}
    </div>
  );
}

/* ───────────── Agents ───────────── */
function Agents({ c }: { c: J }) {
  const runs: Record<number, J[]> = {};
  c.agent_runs.forEach((r: J) => (runs[r.run_no] ??= []).push(r));
  return (
    <div className="space-y-5">
      {Object.entries(runs).map(([n, list]) => (
        <Panel key={n} title={`Run ${n}`}>
          <ol className="divide-y divide-line">{list.map((r) => (
            <li key={r.id} className="px-4 py-3">
              <div className="flex flex-wrap items-center gap-2"><b>{words(r.agent)}</b><Chip tone={r.status === "ok" ? "ok" : r.status === "warn" ? "warn" : "bad"}>{r.status === "ok" ? "Clear" : r.status === "warn" ? "Flagged" : "Error"}</Chip>
                {r.human_intervention && <Chip tone="info">Handed to a person</Chip>}<span className="text-xs text-mute ml-auto num">{r.latency_ms} ms · {r.model}</span></div>
              <p className="mt-1">{r.summary}</p>
              <p className="text-xs text-mute mt-1">Tools: {r.tools.join(", ")}</p>
            </li>))}</ol>
        </Panel>
      ))}
    </div>
  );
}

/* ───────────── Messages & audit ───────────── */
function Activity({ c, internal }: { c: J; internal: boolean }) {
  return (
    <div className="space-y-5">
      <Panel title="Messages to the customer">
        {c.messages.length === 0 ? <Empty title="No messages yet" /> : <ul className="divide-y divide-line">{c.messages.map((m: J) => (
          <li key={m.id} className="px-4 py-3"><div className="text-xs text-mute">{when(m.created_at)} · {m.channel === "whatsapp" ? "WhatsApp" : "SMS"} · {m.language === "hi" ? "हिन्दी" : "English"}</div><p>{m.body}</p></li>))}</ul>}
      </Panel>
      {internal && <Panel title="Audit trail for this claim">
        <ol className="divide-y divide-line max-h-[420px] overflow-auto">{c.audit.map((e: J) => (
          <li key={e.seq} className="px-4 py-2 text-sm flex gap-3"><span className="text-mute num w-10">#{e.seq}</span><span className="w-32 text-mute shrink-0">{when(e.created_at)}</span><span className="font-medium">{e.action}</span>
            <span className="text-xs text-mute truncate" title={JSON.stringify(e.payload)}>{e.payload.to ? `${e.payload.from} → ${e.payload.to}` : ""}</span><span className="ml-auto font-mono text-xs text-mute">{e.hash}</span></li>))}</ol>
      </Panel>}
    </div>
  );
}

/* ───────────── Action rail ───────────── */
type Run = (a: { path: string; json?: unknown; form?: FormData; idem?: string }) => void;

function Box({ title, children }: { title: string; children: ReactNode }) {
  return <section className="panel p-4 space-y-3 border-l-4 border-l-brand"><h3 className="font-serif text-lg font-semibold">{title}</h3>{children}</section>;
}

function Actions({ c, run, busy, role }: { c: J; run: Run; busy: boolean; role: string }) {
  const a = c.actions;
  const myTasks = c.tasks.filter((t: J) => a.my_task_ids.includes(t.id));
  const pending = c.settlements.find((s: J) => s.status === "pending_approval");
  const initiated = c.payments.find((p: J) => p.status === "initiated");
  const chase = c.tasks.filter((t: J) => t.kind === "document_chase" && t.status === "open");
  const none = !a.can_process && !a.can_upload_documents && !myTasks.length && !pending && !a.can_release_payment && !a.can_reconcile_payment && !a.can_submit_estimate;
  return (
    <>
      {role === "policyholder" && chase.length > 0 && <Box title="We need more from you">{chase.map((t: J) => <p key={t.id}>{t.reason}</p>)}
        {c.status === "CLARIFICATION_REQUESTED" && <InfoReply c={c} run={run} busy={busy} />}</Box>}
      {a.can_upload_documents && <Upload c={c} run={run} busy={busy} />}
      {a.can_submit_estimate && <EstimateForm c={c} run={run} busy={busy} />}
      {myTasks.map((t: J) => <TaskForm key={t.id} t={t} c={c} run={run} busy={busy} />)}
      {pending && ["claims_handler", "claims_manager", "finance_approver", "admin"].includes(role) && <Decide s={pending} a={a} run={run} busy={busy} role={role} />}
      {a.can_release_payment && <Box title="Release payment"><p className="text-sm text-mute">Approved for {money(c.settlements.find((s: J) => s.status === "approved")?.net_payable_inr, true)}. Retrying with the same key never pays twice.</p>
        <button className="btn-primary w-full" disabled={busy} onClick={() => run({ path: `/claims/${c.id}/payments`, idem: `rel-${c.id}` })}>Release payment</button></Box>}
      {a.can_reconcile_payment && initiated && <Box title="Bank confirmation"><p className="text-sm text-mute">In the real flow the bank calls back. Here, confirm it manually.</p>
        <button className="btn-primary w-full" disabled={busy} onClick={() => run({ path: `/payments/${initiated.id}/reconcile` })}>Confirm bank credit and close</button></Box>}
      {none && <section className="panel p-4 text-mute text-sm">Nothing for you to do on this claim right now.</section>}
    </>
  );
}

function Upload({ c, run, busy }: { c: J; run: Run; busy: boolean }) {
  const [type, setType] = useState("rc");
  const [file, setFile] = useState<File | null>(null);
  return (
    <Box title="Add a document">
      <div><label className="label" htmlFor="dt2">Type</label><select id="dt2" className="field" value={type} onChange={(e) => setType(e.target.value)}>
        {["rc", "driving_licence", "damage_photo", "fir", "repair_estimate", "other"].map((t) => <option key={t} value={t}>{docLabel(t)}</option>)}</select></div>
      <input type="file" aria-label="Choose file" accept=".pdf,.png,.jpg,.jpeg,.webp,.txt" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
      <button className="btn-ghost w-full" disabled={!file || busy} onClick={() => { const fd = new FormData(); fd.append("doc_type", type); fd.append("file", file!); run({ path: `/claims/${c.id}/documents`, form: fd }); setFile(null); }}>Upload</button>
    </Box>
  );
}

function TaskForm({ t, c, run, busy }: { t: J; c: J; run: Run; busy: boolean }) {
  const outcomes: Record<string, [string, string][]> = {
    survey: [["completed", "Survey complete"]],
    siu_investigation: [["cleared", "Signals cleared"], ["substantiated", "Signals substantiated"]],
    human_review: [["proceed", "Proceed with claim"], ["request_documents", "Ask customer for documents"], ["decline", "Decline claim (manager)"]],
    sla_escalation: [["acknowledged", "Acknowledge escalation"]],
  };
  const [outcome, setOutcome] = useState(outcomes[t.kind][0][0]);
  const [notes, setNotes] = useState("");
  const [over, setOver] = useState<Record<string, string>>({});
  return (
    <Box title={words(t.kind)}>
      <p className="text-sm">{t.reason}</p>
      {t.agent_focus?.points?.length > 0 && (
        <div className="rounded border border-line bg-surface p-2.5 text-sm"><b className="font-semibold">AI suggests checking</b>
          <ul className="list-disc pl-5 mt-1">{t.agent_focus.points.map((x: string) => <li key={x}>{x}</li>)}</ul>
          <p className="text-xs text-mute mt-1">Advice only. You decide.</p></div>)}
      {t.kind === "survey" && c.damaged_components.length > 0 && (
        <fieldset className="space-y-1.5"><legend className="label">Correct a severity if the inspection differs</legend>
          {c.damaged_components.map((d: J) => (
            <div key={d.component} className="flex items-center justify-between gap-2 text-sm"><span>{d.label}</span>
              <select aria-label={`${d.label} severity`} className="field !w-32 !py-1" value={over[d.component] ?? d.severity} onChange={(e) => setOver((o) => ({ ...o, [d.component]: e.target.value }))}>
                {["minor", "moderate", "severe"].map((s) => <option key={s} value={s}>{words(s)}</option>)}</select></div>))}
        </fieldset>)}
      {outcomes[t.kind].length > 1 && <div><label className="label" htmlFor={`o-${t.id}`}>Outcome</label><select id={`o-${t.id}`} className="field" value={outcome} onChange={(e) => setOutcome(e.target.value)}>{outcomes[t.kind].map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></div>}
      <div><label className="label" htmlFor={`n-${t.id}`}>Your findings</label><textarea id={`n-${t.id}`} rows={3} className="field" value={notes} onChange={(e) => setNotes(e.target.value)} /></div>
      <button className="btn-primary w-full" disabled={busy || notes.trim().length < 10} onClick={() => {
        const changed = Object.fromEntries(Object.entries(over).filter(([k, v]) => c.damaged_components.find((d: J) => d.component === k)?.severity !== v));
        run({ path: `/tasks/${t.id}/resolve`, json: { outcome, notes, severity_overrides: changed } });
      }}>{t.kind === "survey" ? "Submit survey" : "Record outcome"}</button>
    </Box>
  );
}

function Decide({ s, a, run, busy, role }: { s: J; a: J; run: Run; busy: boolean; role: string }) {
  const [rationale, setRationale] = useState("");
  const [adj, setAdj] = useState("");
  const [reason, setReason] = useState("");
  const canAdjust = a.can_adjust_settlement;
  return (
    <Box title="Approve settlement">
      <p className="text-sm">Net payable <b className="num">{money(s.net_payable_inr, true)}</b>. Needs {words(s.required_role).toLowerCase()}.</p>
      {a.can_decide_settlement ? (<>
        <div><label className="label" htmlFor="rat">Rationale (required to reject or send back)</label><textarea id="rat" rows={2} className="field" value={rationale} onChange={(e) => setRationale(e.target.value)} /></div>
        <div className="grid grid-cols-3 gap-2">
          <button className="btn-primary" disabled={busy} onClick={() => run({ path: `/settlements/${s.id}/decision`, json: { decision: "approved", rationale } })}>Approve</button>
          <button className="btn-ghost" disabled={busy || rationale.trim().length < 10} onClick={() => run({ path: `/settlements/${s.id}/decision`, json: { decision: "send_back", rationale } })}>Send back</button>
          <button className="btn-danger" disabled={busy || rationale.trim().length < 10 || ["claims_handler"].includes(role)} title={role === "claims_handler" ? "Rejecting needs a claims manager" : ""} onClick={() => run({ path: `/settlements/${s.id}/decision`, json: { decision: "rejected", rationale } })}>Reject</button>
        </div></>
      ) : <p className="text-sm text-amber">{s.maker_id === undefined ? "" : s.maker_id.startsWith("system") ? "Your role isn't senior enough to decide this one." : "You prepared this settlement, so someone else must approve it."}</p>}
      {canAdjust && (
        <details className="border-t border-line pt-3"><summary className="cursor-pointer font-semibold text-sm">Adjust the amount (±10%)</summary>
          <div className="space-y-2 mt-2">
            <div><label className="label" htmlFor="adj">Change in ₹ (negative reduces)</label><input id="adj" inputMode="decimal" className="field" value={adj} onChange={(e) => setAdj(e.target.value)} /></div>
            <div><label className="label" htmlFor="adr">Reason</label><input id="adr" className="field" value={reason} onChange={(e) => setReason(e.target.value)} /></div>
            <button className="btn-ghost w-full" disabled={busy || !adj || reason.trim().length < 10} onClick={() => run({ path: `/settlements/${s.id}/adjust`, json: { adjustment_inr: adj, reason } })}>Apply and become the preparer</button>
            <p className="text-xs text-mute">Adjusting makes you the maker, so you can't also approve it.</p>
          </div></details>)}
    </Box>
  );
}

function EstimateForm({ c, run, busy }: { c: J; run: Run; busy: boolean }) {
  const [v, setV] = useState<Record<string, string>>({});
  const set = (k: string, x: string) => setV((s) => ({ ...s, [k]: x }));
  const lines = Object.entries(v).filter(([, x]) => Number(x) > 0).map(([k, x]) => { const [component, line_type] = k.split("|"); return { component, line_type, amount: x, description: `${component.replace(/_/g, " ")} ${line_type}` }; });
  return (
    <Box title="Submit repair estimate">
      <p className="text-sm text-mute">Enter your quote per damaged part. It's checked against the rate card line by line.</p>
      {c.damaged_components.map((d: J) => (
        <fieldset key={d.component} className="space-y-1"><legend className="text-sm font-semibold">{d.label}</legend>
          <div className="grid grid-cols-3 gap-2">{["part", "labour", "paint"].map((t) => (
            <input key={t} aria-label={`${d.label} ${t}`} placeholder={words(t)} inputMode="decimal" className="field !py-1" value={v[`${d.component}|${t}`] ?? ""} onChange={(e) => set(`${d.component}|${t}`, e.target.value)} />))}</div></fieldset>))}
      <div><label className="label" htmlFor="cons">Consumables</label><input id="cons" inputMode="decimal" className="field" value={v["consumables|consumable"] ?? ""} onChange={(e) => set("consumables|consumable", e.target.value)} /></div>
      <button className="btn-primary w-full" disabled={busy || lines.length === 0} onClick={() => run({ path: `/claims/${c.id}/estimates`, json: { lines } })}>Submit estimate</button>
    </Box>
  );
}

/* ───────────── AI review: what the agent noticed, and what it suggests ───────────── */
const AGENT_STATES = ["HUMAN_REVIEW", "SURVEY_REQUIRED", "INVESTIGATION_REQUIRED"];
const TOOL_LABEL: Record<string, string> = { request_information: "Ask the customer for more information", annotate_task: "Point the reviewer at specific checks", route_to_siu: "Refer to the investigations team" };
const STATE_TONE: Record<string, string> = { proposed: "info", executed: "ok", dismissed: "mute", blocked: "bad" };
const STATE_TEXT: Record<string, string> = { proposed: "Waiting for you", executed: "Done", dismissed: "Dismissed", blocked: "Blocked by the rules" };

function AgentPanel({ c, run, busy, role }: { c: J; run: Run; busy: boolean; role: string }) {
  const r = c.agent_reasoning;
  const acts: J[] = c.agent_actions ?? [];
  const canAct = ["claims_handler", "claims_manager", "admin"].includes(role);
  if (!r && acts.length === 0 && !(canAct && AGENT_STATES.includes(c.status))) return null;
  return (
    <Panel title="AI review" action={<div className="flex items-center gap-2 flex-wrap">
      {r && <Chip tone={r.fallback ? "warn" : "mute"} title={r.error || undefined}>{r.fallback ? "Offline fallback" : r.provider === "offline-heuristic" ? "Offline rules" : "AI model"} · {r.model}</Chip>}
      {canAct && AGENT_STATES.includes(c.status) && <button className="btn-ghost !py-1" disabled={busy} onClick={() => run({ path: `/claims/${c.id}/agent/review` })}>Run again</button>}</div>}>
      <div className="p-4 space-y-4">
        {r ? (<>
          <p className="font-medium">{r.summary}</p>
          {r.explanation && <p className="text-[15px]">{r.explanation}</p>}
          {r.inconsistencies?.length > 0 && <div><h4 className="label">Things that do not line up</h4>
            <ul className="space-y-1.5">{r.inconsistencies.map((i: J, n: number) => <li key={`${i.code}-${n}`} className="flex gap-2"><span className="mt-2 h-1.5 w-1.5 rounded-full bg-[#D98E04] shrink-0" aria-hidden /><span>{i.text}</span></li>)}</ul></div>}
          {r.missing_information?.length > 0 && <div><h4 className="label">Still missing</h4>
            <ul className="space-y-1.5">{r.missing_information.map((m: J, n: number) => <li key={n} className="flex gap-2"><Chip tone={m.audience === "customer" ? "info" : "mute"}>{m.audience === "customer" ? "Ask customer" : "Internal"}</Chip><span>{m.text}</span></li>)}</ul></div>}
          {r.inconsistencies?.length === 0 && r.missing_information?.length === 0 && <p className="text-mute text-sm">Nothing inconsistent or missing was found.</p>}
        </>) : <p className="text-mute text-sm">No AI review has been run on this claim yet.</p>}

        {acts.length > 0 && <div><h4 className="label">Suggested next steps</h4>
          <ul className="space-y-3">{acts.map((a) => <ActionRow key={a.id} a={a} c={c} run={run} busy={busy} canAct={canAct} />)}</ul></div>}
        <p className="text-xs text-mute border-t border-line pt-3">The AI can read, compare and suggest. It cannot approve, reject, pay, change an amount or override cover. Those stay with people and fixed rules.</p>
      </div>
    </Panel>
  );
}

function ActionRow({ a, c, run, busy, canAct }: { a: J; c: J; run: Run; busy: boolean; canAct: boolean }) {
  const [notes, setNotes] = useState("");
  const [open, setOpen] = useState(false);
  const detail: string[] = a.action === "request_information" ? [...(a.params.questions ?? []), ...(a.params.documents ?? []).map((d: string) => docLabel(d))]
    : a.action === "annotate_task" ? a.params.focus_points ?? [] : a.action === "route_to_siu" ? [a.params.reason] : [JSON.stringify(a.params)];
  const failed = (a.gate ?? []).filter((g: J) => !g.ok);
  const decide = (decision: "accept" | "dismiss") => run({ path: `/claims/${c.id}/agent-actions/${a.id}/decision`, json: { decision, notes } });
  return (
    <li className="rounded border border-line p-3 space-y-2">
      <div className="flex items-center gap-2 flex-wrap"><b>{TOOL_LABEL[a.action] ?? words(a.action)}</b><Chip tone={STATE_TONE[a.status] ?? "mute"}>{STATE_TEXT[a.status] ?? a.status}</Chip>
        {a.autonomy === "auto" && <Chip tone="mute" title="Advice-only step the system may run by itself">Automatic</Chip>}</div>
      <ul className="list-disc pl-5 text-sm">{detail.map((d) => <li key={d}>{d}</li>)}</ul>
      {a.rationale && <p className="text-sm text-mute">Why: {a.rationale}</p>}
      {failed.length > 0 && <p className="text-sm text-bad">Not allowed: {failed.map((g: J) => g.text).join("; ")}</p>}
      {a.decision_notes && <p className="text-sm text-mute">Decision note: {a.decision_notes}</p>}
      {a.status === "proposed" && canAct && (<>
        {open && <div><label className="label" htmlFor={`dn-${a.id}`}>Reason for dismissing (10+ characters)</label><textarea id={`dn-${a.id}`} rows={2} className="field" value={notes} onChange={(e) => setNotes(e.target.value)} /></div>}
        <div className="flex gap-2">
          <button className="btn-primary" disabled={busy} onClick={() => decide("accept")}>Accept and do it</button>
          {open ? <button className="btn-ghost" disabled={busy || notes.trim().length < 10} onClick={() => decide("dismiss")}>Confirm dismiss</button>
            : <button className="btn-ghost" disabled={busy} onClick={() => setOpen(true)}>Dismiss</button>}
        </div></>)}
      <details className="text-xs text-mute"><summary className="cursor-pointer">Rule checks ({(a.gate ?? []).filter((g: J) => g.ok).length}/{(a.gate ?? []).length} passed)</summary>
        <ul className="mt-1 space-y-0.5">{(a.gate ?? []).map((g: J) => <li key={g.code}>{g.ok ? "✓" : "✗"} {g.text}</li>)}</ul></details>
    </li>
  );
}

function InfoReply({ c, run, busy }: { c: J; run: Run; busy: boolean }) {
  const [answer, setAnswer] = useState("");
  return (
    <div className="space-y-2 border-t border-line pt-3">
      <label className="label" htmlFor="ir">Your reply</label>
      <textarea id="ir" rows={3} className="field" value={answer} maxLength={2000} onChange={(e) => setAnswer(e.target.value)} placeholder="Type your answer here. You can also add a document below." />
      <button className="btn-primary w-full" disabled={busy || answer.trim().length < 3} onClick={() => { run({ path: `/claims/${c.id}/info-response`, json: { answer } }); setAnswer(""); }}>Send reply</button>
    </div>
  );
}
