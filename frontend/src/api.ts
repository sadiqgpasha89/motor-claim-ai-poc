// eslint-disable-next-line @typescript-eslint/no-explicit-any
export type J = any;

const BASE = "/api/v1";
const KEY = "mc_token";

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string, public details?: J) {
    super(message);
  }
}

export const token = {
  get: () => localStorage.getItem(KEY),
  set: (t: string) => localStorage.setItem(KEY, t),
  clear: () => localStorage.removeItem(KEY),
};

export async function api<T = J>(path: string, init: RequestInit & { json?: unknown; form?: FormData; idem?: string } = {}): Promise<T> {
  const headers = new Headers(init.headers);
  const t = token.get();
  if (t) headers.set("Authorization", `Bearer ${t}`);
  let body: BodyInit | undefined;
  if (init.json !== undefined) {
    headers.set("Content-Type", "application/json");
    body = JSON.stringify(init.json);
  } else if (init.form) body = init.form;
  if (init.idem) headers.set("Idempotency-Key", init.idem);
  const res = await fetch(BASE + path, { ...init, headers, body });
  if (res.status === 204) return undefined as T;
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const e = data?.error ?? {};
    const detail = Array.isArray(e.details) && e.details.length ? `: ${e.details.map((d: J) => `${d.field} ${d.message}`).join("; ")}` : "";
    if (res.status === 401 && path !== "/auth/login") {
      token.clear();
      window.dispatchEvent(new Event("mc-logout"));
    }
    throw new ApiError(res.status, e.code ?? "ERROR", (e.message ?? res.statusText) + detail, e.details);
  }
  return data as T;
}

const inr = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 });
const inr2 = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", minimumFractionDigits: 2, maximumFractionDigits: 2 });
export const money = (v: string | number | null | undefined, precise = false) =>
  v === null || v === undefined || v === "" ? "—" : (precise ? inr2 : inr).format(Number(v));

export const when = (iso?: string | null) =>
  iso ? new Date(iso).toLocaleString("en-IN", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" }) : "—";
export const day = (iso?: string | null) => (iso ? new Date(iso).toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" }) : "—");

export const words = (s?: string | null) => (s ?? "").replace(/_/g, " ").toLowerCase().replace(/^\w/, (c) => c.toUpperCase());

/** Fetches a protected file (needs the bearer token, so it cannot be a plain <img src>) as a blob. */
export async function fetchBlob(path: string): Promise<Blob> {
  const t = token.get();
  const res = await fetch(BASE + path, { headers: t ? { Authorization: `Bearer ${t}` } : {} });
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    throw new ApiError(res.status, data?.error?.code ?? "ERROR", data?.error?.message ?? "Could not load the file");
  }
  return res.blob();
}

const DOC_LABEL: Record<string, string> = { rc: "Registration certificate", driving_licence: "Driving licence", damage_photo: "Damage photo", fir: "FIR copy", repair_estimate: "Repair estimate", other: "Other document" };
export const docLabel = (t: string) => DOC_LABEL[t] ?? words(t);
