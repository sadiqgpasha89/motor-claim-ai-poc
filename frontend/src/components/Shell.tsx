import { NavLink, Outlet, useNavigate } from "react-router-dom";
import { ROLE_LABEL, useAuth } from "../auth";
import { ToastProvider } from "./Toast";

type Item = { to: string; label: string; roles: string[] };
const STAFF = ["claims_handler", "claims_manager", "finance_approver", "auditor", "admin", "fnol_executive", "siu_investigator", "surveyor"];
const NAV: Item[] = [
  { to: "/", label: "Overview", roles: ["claims_handler", "claims_manager", "finance_approver", "auditor", "admin", "fnol_executive", "siu_investigator", "surveyor"] },
  { to: "/claims", label: "Claims", roles: [...STAFF, "policyholder", "garage"] },
  { to: "/library", label: "Use-case library", roles: STAFF },
  { to: "/claims/new", label: "Report a claim", roles: ["policyholder", "fnol_executive", "claims_handler", "admin"] },
  { to: "/tasks", label: "My work", roles: ["claims_handler", "claims_manager", "surveyor", "siu_investigator", "admin"] },
  { to: "/approvals", label: "Approvals", roles: ["claims_handler", "claims_manager", "finance_approver", "admin"] },
  { to: "/payments", label: "Payments", roles: ["finance_approver", "auditor", "claims_manager", "admin"] },
  { to: "/audit", label: "Audit trail", roles: ["auditor", "claims_manager", "admin"] },
];

export default function Shell() {
  const { user, logout } = useAuth();
  const nav = useNavigate();
  if (!user) return null;
  const items = NAV.filter((n) => n.roles.includes(user.role));
  return (
    <div className="min-h-screen md:grid md:grid-cols-[232px_1fr]">
      <aside className="bg-ink text-white md:min-h-screen md:sticky md:top-0 md:h-screen flex md:flex-col">
        <div className="px-5 py-5 hidden md:block">
          <div className="font-serif text-xl leading-tight">MotorClaim<span className="text-[#9AA7FF]"> AI</span></div>
          <div className="text-xs text-white/60 mt-1">Claims desk · synthetic data</div>
        </div>
        <nav aria-label="Primary" className="flex md:flex-col gap-1 px-2 md:px-3 py-2 overflow-x-auto flex-1">
          {items.map((n) => (
            <NavLink key={n.to} to={n.to} end={n.to === "/" || n.to === "/claims"}
              className={({ isActive }) => `rounded-md px-3 py-2 text-sm font-medium whitespace-nowrap ${isActive ? "bg-white/15 text-white" : "text-white/70 hover:bg-white/10"}`}>
              {n.label}
            </NavLink>
          ))}
        </nav>
        <div className="hidden md:block px-5 py-4 border-t border-white/10 text-sm">
          <div className="font-semibold">{user.name}</div>
          <div className="text-white/60 text-xs mb-3">{ROLE_LABEL[user.role] ?? user.role}</div>
          <button className="text-xs underline text-white/80" onClick={() => { logout(); nav("/login"); }}>Sign out</button>
        </div>
        <button className="md:hidden px-3 text-xs underline" onClick={() => { logout(); nav("/login"); }}>Sign out</button>
      </aside>
      <main className="px-4 md:px-8 py-6 max-w-[1280px] w-full"><ToastProvider><Outlet /></ToastProvider></main>
    </div>
  );
}
