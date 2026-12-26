// The vault opens with the person's own password, for a quarter of an hour, on this device only.
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { post } from "../../../shared/api";
import { act } from "../../../shared/dialogs";
import { FormDialog } from "../../../shared/form";
import { useGet } from "../../../shared/load";

const Ctx = createContext(null);
export const useVault = () => useContext(Ctx);

/** Seconds left until a moment, counting down on the screen. */
export function useSecondsTo(until) {
  const [, tick] = useState(0);
  useEffect(() => { if (!until) return undefined; const t = setInterval(() => tick((n) => n + 1), 1000); return () => clearInterval(t); }, [until]);
  return until ? Math.max(0, Math.round(until - Date.now() / 1000)) : 0;
}

export function VaultLock({ children }) {
  const g = useGet("/vault/status");
  const [asking, setAsking] = useState(false);
  const waiting = useRef(null);
  const [until, setUntil] = useState(null);
  useEffect(() => { if (g.data) setUntil(g.data.until || null); }, [g.data]);
  const left = useSecondsTo(until);
  const open = left > 0;
  useEffect(() => { if (until && !open) setUntil(null); }, [until, open]);
  const isOpen = useRef(false);
  isOpen.current = open;
  const answer = (ok) => { setAsking(false); waiting.current?.(ok); waiting.current = null; };
  const unlock = useCallback(() => (isOpen.current ? Promise.resolve(true) : new Promise((done) => { waiting.current = done; setAsking(true); })), []);
  /** Does something that needs the open vault. Returns undefined when the person did not unlock it. */
  const withVault = useCallback(async (fn) => {
    if (!await unlock()) return undefined;
    try { return await fn(); } catch (e) {
      if (e.status !== 423) throw e;
      setUntil(null); isOpen.current = false; // it closed meanwhile
      return await unlock() ? fn() : undefined;
    }
  }, [unlock]);
  const lock = useCallback(() => act(async () => { await post("/vault/lock"); setUntil(null); }, "Locked"), []);
  const value = useMemo(() => ({ status: g, open, left, unlock, withVault, lock }), [g, open, left, unlock, withVault, lock]);
  return (
    <Ctx.Provider value={value}>{children}
      <FormDialog open={asking} onClose={() => answer(isOpen.current)} title="Unlock the passwords" submitLabel="Unlock" note="With your own sign-in password. They stay open for 15 minutes on this device, and everything you look at or copy is written down."
        fields={[{ name: "password", label: "Your password", type: "password", required: true, autoComplete: "current-password", full: true }, g.data?.mfa && { name: "code", label: "6-digit code from your phone", required: true, max: 6, autoComplete: "one-time-code" }].filter(Boolean)}
        onSubmit={async (v) => { const r = await post("/vault/unlock", v); setUntil(r.until); isOpen.current = true; }} />
    </Ctx.Provider>
  );
}
