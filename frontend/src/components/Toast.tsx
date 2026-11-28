import { createContext, useCallback, useContext, useRef, useState, type ReactNode } from "react";

type Toast = { id: number; text: string; tone: "ok" | "bad" };
const Ctx = createContext<(text: string, tone?: Toast["tone"]) => void>(() => undefined);
export const useToast = () => useContext(Ctx);

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<Toast[]>([]);
  const n = useRef(0);
  const push = useCallback((text: string, tone: Toast["tone"] = "ok") => {
    const id = ++n.current;
    setItems((x) => [...x.slice(-2), { id, text, tone }]);
    window.setTimeout(() => setItems((x) => x.filter((t) => t.id !== id)), 4500);
  }, []);
  return (
    <Ctx.Provider value={push}>
      {children}
      <div className="fixed bottom-4 right-4 z-50 space-y-2" role="status" aria-live="polite">
        {items.map((t) => (
          <div key={t.id} className={`rounded-md px-4 py-2.5 text-sm font-medium shadow-lg border ${t.tone === "ok" ? "bg-ok-soft text-ok border-ok/30" : "bg-bad-soft text-bad border-bad/30"}`}>{t.text}</div>
        ))}
      </div>
    </Ctx.Provider>
  );
}
