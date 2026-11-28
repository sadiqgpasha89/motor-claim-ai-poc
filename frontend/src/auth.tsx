import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { api, token, type J } from "./api";

export interface User { id: string; email: string; name: string; role: string; garage_id?: string | null }
interface Ctx { user: User | null; loading: boolean; login: (email: string, password: string) => Promise<User>; logout: () => void }

const AuthCtx = createContext<Ctx>(null as unknown as Ctx);
export const useAuth = () => useContext(AuthCtx);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(!!token.get());

  const logout = useCallback(() => { token.clear(); setUser(null); }, []);
  useEffect(() => {
    window.addEventListener("mc-logout", logout);
    return () => window.removeEventListener("mc-logout", logout);
  }, [logout]);
  useEffect(() => {
    if (!token.get()) return;
    api<User>("/auth/me").then(setUser).catch(() => token.clear()).finally(() => setLoading(false));
  }, []);

  const login = async (email: string, password: string) => {
    const r = await api<J>("/auth/login", { method: "POST", json: { email, password } });
    token.set(r.access_token);
    setUser(r.user);
    return r.user as User;
  };
  return <AuthCtx.Provider value={{ user, loading, login, logout }}>{children}</AuthCtx.Provider>;
}

export const ROLE_LABEL: Record<string, string> = {
  policyholder: "Policyholder", fnol_executive: "FNOL executive", claims_handler: "Claims handler", surveyor: "Surveyor",
  garage: "Garage", siu_investigator: "SIU investigator", claims_manager: "Claims manager", finance_approver: "Finance approver",
  auditor: "Auditor", admin: "Administrator",
};
