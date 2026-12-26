// Who is signed in, what they may do, and where they belong.
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { Navigate, useLocation } from "react-router-dom";
import { branchPick, get, onSession, post } from "./api";
import { forget } from "./load";
import { ErrorBox, Waiting } from "./view";

const Ctx = createContext(null);
export const useAuth = () => useContext(Ctx);

// Customer portals and where each one lives. Staff use /erp.
export const PORTALS = { owner: "/owner", investor: "/investor", tenant: "/tenant", buyer: "/buyer" };
export const PORTAL_NAME = { owner: "Property owner", investor: "Investor", tenant: "Tenant", buyer: "Buyer" };
export const isPortal = (u) => !!u && u.role in PORTALS;
export const homeFor = (u) => PORTALS[u?.role] || "/erp";

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null); // null = checking, false = signed out
  const [problem, setProblem] = useState(null); // the server could not be asked: not the same as signed out
  const [left, setLeft] = useState(""); // "expired", or "signed-out" on purpose
  const refresh = useCallback(async () => {
    setProblem(null);
    try {
      const u = (await get("/auth/session")).user || false;
      setUser(u);
      return u;
    } catch (e) {
      if (e.detail === "mfa_setup_required") return get("/auth/me").then((u) => { setUser(u); return u; }, () => { setUser(false); return false; });
      setProblem(e);
      return null;
    }
  }, []);
  useEffect(() => { refresh(); }, [refresh]);
  useEffect(() => {
    onSession({
      expired: () => { setLeft("expired"); setUser(false); },
      mfa: () => setUser((u) => (u ? { ...u, mfa_setup_required: true } : u)),
    });
  }, []);

  const entered = useCallback((u) => { setLeft(""); forget(); setUser(u); return u; }, []);
  const value = useMemo(() => ({
    user, problem, refresh, expired: left === "expired", signedOut: left === "signed-out",
    can: (module, action = "r") => !!user && (user.permissions?.[module] || "").includes(action),
    async login(email, password, portal) { const r = await post("/auth/login", { email, password, portal }); return r.mfa_required ? r : entered(r); },
    async verifyMfa(mfa_token, code) { return entered(await post("/auth/mfa/login", { mfa_token, code })); },
    async switchTo(role) { return entered(await post("/auth/switch", { role })); },
    async logout() {
      try { await post("/auth/logout"); } catch { /* already signed out */ }
      branchPick.set(""); // the next person on this computer starts clean
      forget();
      setLeft("signed-out");
      setUser(false);
    },
    entered,
  }), [user, problem, refresh, left, entered]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

function useDoor(allowed, signIn) {
  const { user, problem, refresh, signedOut } = useAuth();
  const loc = useLocation();
  if (user === null) return problem ? <div className="mx-auto max-w-md p-6 pt-24"><ErrorBox error={problem} onRetry={refresh} /></div> : <Waiting full text="Checking your session…" />;
  // after an expired session people come back to the same page, with its filters; after signing out they start fresh
  if (!user) return <Navigate to={signIn} replace state={signedOut ? undefined : { from: loc.pathname + loc.search }} />;
  if (!allowed(user)) return <Navigate to={homeFor(user)} replace />;
  if (user.mfa_setup_required && loc.pathname !== "/erp/setup-2-step") return <Navigate to="/erp/setup-2-step" replace />;
  return null;
}

export function Staff({ children }) { return useDoor((u) => !isPortal(u), "/erp/login") || children; }
export function Portal({ role, children }) { return useDoor((u) => u.role === role, `/login/${role}`) || children; }
export function SignedIn({ children }) { return useDoor(() => true, "/erp/login") || children; }

/** Shows a page only to people whose role includes it. rights: "leads", "finance:w", or several: "settings|properties". */
export function Gate({ rights, children }) {
  const { can } = useAuth();
  if (rights && !rights.split("|").some((r) => can(...r.split(":")))) {
    return <div className="p-6 sm:p-10" data-testid="access-denied"><h1 className="font-heading text-xl font-semibold">This section is not part of your role</h1><p className="mt-2 text-sm text-slate-500">Ask an administrator if you need it.</p></div>;
  }
  return children;
}
