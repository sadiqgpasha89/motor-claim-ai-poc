import { useQuery } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { api, type J } from "../api";
import { ROLE_LABEL, useAuth } from "../auth";
import { ErrorBox } from "../components/ui";

export default function Login() {
  const { login } = useAuth();
  const nav = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const personas = useQuery({ queryKey: ["personas"], queryFn: () => api<J>("/auth/personas") });

  const go = async (e: string, p: string) => {
    setBusy(true); setErr(null);
    try { await login(e, p); nav("/"); } catch (x) { setErr(x); } finally { setBusy(false); }
  };
  const submit = (e: FormEvent) => { e.preventDefault(); void go(email, password); };

  return (
    <div className="min-h-screen grid lg:grid-cols-[1.1fr_1fr]">
      <section className="bg-ink text-white px-8 md:px-14 py-12 flex flex-col justify-between">
        <div className="font-serif text-2xl">MotorClaim<span className="text-[#9AA7FF]"> AI</span></div>
        <div className="my-14 max-w-xl">
          <h1 className="font-serif text-4xl md:text-5xl leading-[1.08]">A fender-bender at 9&nbsp;am, paid before lunch. A flood total loss, never paid by a machine alone.</h1>
          <p className="mt-6 text-white/70 text-lg max-w-lg">Eleven agents read the documents, check the policy, price the repair and route the claim by risk. People approve every rupee beyond the fast-track limit.</p>
        </div>
        <p className="text-sm text-white/50">Proof of concept. Every customer, vehicle, garage and payment is synthetic.</p>
      </section>
      <section className="px-8 md:px-14 py-12 flex flex-col justify-center gap-8">
        <form onSubmit={submit} className="max-w-sm w-full space-y-4">
          <h2 className="font-serif text-2xl">Sign in</h2>
          <div><label htmlFor="e" className="label">Email</label><input id="e" className="field" type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} /></div>
          <div><label htmlFor="p" className="label">Password</label><input id="p" className="field" type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} /></div>
          <ErrorBox error={err} />
          <button className="btn-primary w-full" disabled={busy}>Sign in</button>
        </form>
        {personas.data?.enabled && (
          <div className="max-w-md">
            <h3 className="font-semibold mb-1">Try a role</h3>
            <p className="text-mute text-sm mb-3">Each role sees a different slice of the same claims. Switch roles to walk a claim from report to payment.</p>
            <div className="grid grid-cols-2 gap-2">
              {personas.data.personas.map((p: J) => (
                <button key={p.id} disabled={busy} onClick={() => go(p.email, personas.data.password)}
                  className="text-left rounded-md border border-line bg-paper px-3 py-2 hover:border-brand hover:bg-brand-soft">
                  <div className="text-sm font-semibold">{ROLE_LABEL[p.role] ?? p.role}</div>
                  <div className="text-xs text-mute truncate">{p.name}</div>
                </button>
              ))}
            </div>
          </div>
        )}
      </section>
    </div>
  );
}
