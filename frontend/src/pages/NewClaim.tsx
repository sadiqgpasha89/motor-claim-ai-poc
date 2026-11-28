import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, day, money, words, type J } from "../api";
import { ErrorBox, Panel, Spinner } from "../components/ui";

const LOSS = ["collision", "overturning", "fire", "flood", "theft", "vandalism", "natural_calamity"];
const SEV = ["minor", "moderate", "severe"] as const;
const DOCS: [string, string][] = [["rc", "Registration certificate"], ["driving_licence", "Driving licence"], ["damage_photo", "Photo of the damage"], ["fir", "FIR copy"]];
const STEPS = ["Your policy", "What happened", "The damage", "Documents"];

function localNow() {
  const d = new Date(Date.now() - 3600_000);
  d.setMinutes(d.getMinutes() - d.getTimezoneOffset());
  return d.toISOString().slice(0, 16);
}

function sampleFiles(reg: string, name: string): Record<string, File> {
  const png = new Uint8Array(64);
  png.set([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
  crypto.getRandomValues(png.subarray(8));
  return {
    rc: new File([`Registration Number: ${reg}\nOwner: ${name}\n`], "rc-sample.txt", { type: "text/plain" }),
    driving_licence: new File([`Licence Number: KA0120200012345\nName: ${name}\nValid Until: 2031-03-31\n`], "licence-sample.txt", { type: "text/plain" }),
    damage_photo: new File([png], "damage-sample.png", { type: "image/png" }),
    fir: new File([`FIR Number: FIR-${Math.floor(Math.random() * 9000 + 1000)}\nName: ${name}\n`], "fir-sample.txt", { type: "text/plain" }),
  };
}

export default function NewClaim() {
  const nav = useNavigate();
  const [step, setStep] = useState(0);
  const [policyId, setPolicyId] = useState("");
  const [f, setF] = useState({
    loss_type: "collision", incident: localNow(), location: "", description: "", fir_number: "", garage_id: "", lang: "en",
    licence_valid: true, alcohol: false, injury: false, third_party: false, airbags: false,
  });
  const [comps, setComps] = useState<Record<string, string>>({});
  const [files, setFiles] = useState<Record<string, File>>({});
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState<unknown>(null);

  const policies = useQuery({ queryKey: ["policies"], queryFn: () => api<J[]>("/reference/policies") });
  const policy = policies.data?.find((p) => p.id === policyId);
  const catalog = useQuery({ queryKey: ["components", policy?.segment], enabled: !!policy, queryFn: () => api<J[]>(`/reference/components?segment=${policy!.segment}`) });
  const garages = useQuery({ queryKey: ["garages"], queryFn: () => api<J[]>("/reference/garages") });

  const firNeeded = ["theft", "fire", "vandalism"].includes(f.loss_type) || f.injury || f.third_party;
  const needsDamage = f.loss_type !== "theft";
  const docList = useMemo(() => DOCS.filter(([k]) => (k !== "fir" || firNeeded) && (k !== "damage_photo" || needsDamage)), [firNeeded, needsDamage]);
  const set = <K extends keyof typeof f>(k: K, v: (typeof f)[K]) => setF((s) => ({ ...s, [k]: v }));

  const valid = [
    !!policyId,
    !!f.incident && f.description.trim().length >= 10,
    !needsDamage || Object.keys(comps).length > 0,
    docList.every(([k]) => files[k]),
  ];

  async function submit() {
    setErr(null);
    try {
      setBusy("Creating your claim…");
      const claim = await api<J>("/claims", { method: "POST", json: {
        policy_id: policyId, loss_type: f.loss_type, incident_at: new Date(f.incident).toISOString(), location: f.location, description: f.description,
        licence_valid: f.licence_valid, alcohol_involved: f.alcohol, injury: f.injury, third_party_involved: f.third_party, airbags_deployed: f.airbags,
        fir_number: f.fir_number, garage_id: f.garage_id || null, preferred_language: f.lang,
        damaged_components: needsDamage ? Object.entries(comps).map(([component, severity]) => ({ component, severity })) : [],
      } });
      for (const [type] of docList) {
        setBusy(`Uploading ${words(type).toLowerCase()}…`);
        const fd = new FormData();
        fd.append("doc_type", type);
        fd.append("file", files[type]);
        await api(`/claims/${claim.id}/documents`, { method: "POST", form: fd });
      }
      setBusy("Agents are reviewing your claim…");
      await api(`/claims/${claim.id}/process`, { method: "POST" });
      nav(`/claims/${claim.id}`);
    } catch (e) { setErr(e); setBusy(""); }
  }

  return (
    <div className="max-w-3xl space-y-5">
      <header><h1 className="text-3xl font-semibold">Report a claim</h1><p className="text-mute">Four short steps. Most minor claims are decided in seconds.</p></header>
      <ol className="flex gap-2 flex-wrap" aria-label="Steps">
        {STEPS.map((s, i) => (
          <li key={s}><button type="button" onClick={() => i <= step && setStep(i)} aria-current={i === step ? "step" : undefined}
            className={`rounded-full px-3 py-1 text-sm font-semibold border ${i === step ? "bg-brand text-white border-brand" : i < step ? "bg-brand-soft text-brand border-brand-soft" : "bg-paper text-mute border-line"}`}>{s}</button></li>
        ))}
      </ol>

      <Panel>
        <div className="p-5 space-y-4">
          {step === 0 && (policies.isLoading ? <Spinner /> : (
            <fieldset className="space-y-2"><legend className="font-serif text-xl mb-2">Which vehicle was involved?</legend>
              {policies.data?.map((p) => (
                <label key={p.id} className={`flex items-start gap-3 rounded-md border p-3 cursor-pointer ${policyId === p.id ? "border-brand bg-brand-soft" : "border-line"}`}>
                  <input type="radio" name="policy" className="mt-1" checked={policyId === p.id} onChange={() => { setPolicyId(p.id); setComps({}); }} />
                  <span><b>{p.make} {p.model}</b> <span className="num text-mute">{p.vehicle_reg}</span>
                    <span className="block text-sm text-mute">{p.policy_number} · valid until {day(p.period_end)} · insured value {money(p.idv_inr)}</span></span>
                </label>
              ))}
            </fieldset>
          ))}

          {step === 1 && (<>
            <h2 className="font-serif text-xl">What happened?</h2>
            <div className="grid sm:grid-cols-2 gap-4">
              <div><label className="label" htmlFor="lt">Type of loss</label><select id="lt" className="field" value={f.loss_type} onChange={(e) => set("loss_type", e.target.value)}>{LOSS.map((l) => <option key={l} value={l}>{words(l)}</option>)}</select></div>
              <div><label className="label" htmlFor="dt">When did it happen?</label><input id="dt" type="datetime-local" max={localNow()} className="field" value={f.incident} onChange={(e) => set("incident", e.target.value)} /></div>
              <div className="sm:col-span-2"><label className="label" htmlFor="lc">Where?</label><input id="lc" className="field" value={f.location} onChange={(e) => set("location", e.target.value)} placeholder="Road, area, city" /></div>
              <div className="sm:col-span-2"><label className="label" htmlFor="ds">Describe it in a few sentences</label><textarea id="ds" rows={3} className="field" value={f.description} onChange={(e) => set("description", e.target.value)} />
                <p className="text-xs text-mute mt-1">{f.description.trim().length < 10 ? "At least 10 characters." : "Agents read this text as data only; it can't change how a claim is decided."}</p></div>
            </div>
            <div className="grid sm:grid-cols-2 gap-x-6 gap-y-2">
              {([["licence_valid", "The driver held a valid licence for this vehicle"], ["injury", "Someone was injured"], ["third_party", "Another vehicle or person was involved"], ["airbags", "Airbags deployed"], ["alcohol", "The driver had consumed alcohol or drugs"]] as const).map(([k, t]) => (
                <label key={k} className="flex items-center gap-2"><input type="checkbox" checked={f[k as keyof typeof f] as boolean} onChange={(e) => set(k as keyof typeof f, e.target.checked as never)} />{t}</label>
              ))}
            </div>
            <div className="grid sm:grid-cols-3 gap-4">
              <div><label className="label" htmlFor="fir">FIR number (if filed)</label><input id="fir" className="field" value={f.fir_number} onChange={(e) => set("fir_number", e.target.value)} /></div>
              <div><label className="label" htmlFor="gr">Preferred garage</label><select id="gr" className="field" value={f.garage_id} onChange={(e) => set("garage_id", e.target.value)}><option value="">No preference</option>{garages.data?.map((g) => <option key={g.id} value={g.id}>{g.name}{g.network ? "" : " (non-network)"}</option>)}</select></div>
              <div><label className="label" htmlFor="ln">Updates in</label><select id="ln" className="field" value={f.lang} onChange={(e) => set("lang", e.target.value)}><option value="en">English</option><option value="hi">हिन्दी</option></select></div>
            </div>
          </>)}

          {step === 2 && (<>
            <h2 className="font-serif text-xl">Which parts are damaged?</h2>
            {!needsDamage ? <p className="text-mute">Theft claims don't need a damage list. Continue to documents.</p> : (
              <div className="grid sm:grid-cols-2 gap-2">
                {catalog.data?.map((c) => {
                  const sev = comps[c.key];
                  return (
                    <div key={c.key} className={`rounded-md border p-2.5 ${sev ? "border-brand bg-brand-soft/50" : "border-line"}`}>
                      <div className="font-medium text-sm">{c.label}{c.high_risk && <span className="text-xs text-amber ml-2">needs inspection</span>}</div>
                      <div role="group" aria-label={`${c.label} severity`} className="flex gap-1 mt-1.5">
                        {SEV.map((s) => (
                          <button key={s} type="button" aria-pressed={sev === s}
                            onClick={() => setComps((m) => { const n = { ...m }; if (n[c.key] === s) delete n[c.key]; else n[c.key] = s; return n; })}
                            className={`flex-1 rounded px-2 py-1 text-xs font-semibold border ${sev === s ? "bg-brand text-white border-brand" : "bg-paper border-line hover:bg-ground"}`}>{words(s)}</button>
                        ))}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </>)}

          {step === 3 && (<>
            <h2 className="font-serif text-xl">Upload your documents</h2>
            <p className="text-mute text-sm">PDF, JPG, PNG, WEBP or TXT, up to 5 MB each. Text and text-based PDFs are read automatically; photos are kept for a person to verify.</p>
            {docList.map(([k, label]) => (
              <div key={k} className="flex flex-wrap items-center gap-3"><label className="label !mb-0 w-52" htmlFor={`f-${k}`}>{label}</label>
                <input id={`f-${k}`} type="file" accept=".pdf,.png,.jpg,.jpeg,.webp,.txt" onChange={(e) => { const file = e.target.files?.[0]; if (file) setFiles((s) => ({ ...s, [k]: file })); }} />
                {files[k] && <span className="text-sm text-ok">{files[k].name}</span>}</div>
            ))}
            <button type="button" className="btn-ghost" onClick={() => policy && setFiles(sampleFiles(policy.vehicle_reg, policy.holder_name))}>Attach sample documents for this vehicle</button>
          </>)}
          <ErrorBox error={err} />
        </div>
        <div className="px-5 py-3 border-t border-line flex justify-between">
          <button className="btn-ghost" disabled={step === 0 || !!busy} onClick={() => setStep(step - 1)}>Back</button>
          {step < 3
            ? <button className="btn-primary" disabled={!valid[step]} onClick={() => setStep(step + 1)}>Continue</button>
            : <button className="btn-primary" disabled={!valid.every(Boolean) || !!busy} onClick={submit}>{busy || "Submit claim"}</button>}
        </div>
      </Panel>
    </div>
  );
}
