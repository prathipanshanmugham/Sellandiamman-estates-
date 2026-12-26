import { useState } from "react";
import { Link, Navigate, useLocation, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { ArrowRight, Eye, EyeOff } from "lucide-react";
import { errMsg, post } from "../shared/api";
import { IS_DEMO } from "../shared/base";
import { useMeta } from "../shared/meta";
import { homeFor, useAuth } from "../shared/session";
import { KINDS, Shell } from "./Shell";

export function PasswordField({ id, label, value, onChange, autoComplete, testid, hint, min }) {
  const [show, setShow] = useState(false);
  return (
    <div><label className="lbl" htmlFor={id}>{label}</label>
      <div className="relative"><input id={id} type={show ? "text" : "password"} required minLength={min} autoComplete={autoComplete} autoCapitalize="none" spellCheck={false} className="inp !pr-11" value={value} onChange={(e) => onChange(e.target.value)} data-testid={testid} />
        <button type="button" className="absolute inset-y-0 right-0 px-3 text-slate-500" onClick={() => setShow(!show)} aria-label={show ? "Hide the password" : "Show the password"}>{show ? <EyeOff size={17} /> : <Eye size={17} />}</button></div>
      {hint && <p className="hint">{hint}</p>}
    </div>
  );
}

function SignIn({ kind }) {
  const k = KINDS[kind];
  useMeta({ title: k.title, noindex: true });
  const { user, login, verifyMfa, expired } = useAuth();
  const nav = useNavigate();
  const loc = useLocation();
  const [mode, setMode] = useState("login"); // login, mfa, forgot
  const [v, setV] = useState({ email: "", password: "", code: "", token: "" });
  const [state, setState] = useState({ busy: false, error: "", sent: "" });
  const set = (name) => (value) => setV((x) => ({ ...x, [name]: value }));
  const go = (m) => { setMode(m); setState({ busy: false, error: "", sent: "" }); };
  const from = loc.state?.from || "";
  const after = (u) => (from === homeFor(u) || from.startsWith(`${homeFor(u)}/`) || from.startsWith(`${homeFor(u)}?`) ? from : homeFor(u));
  if (user) return <Navigate to={after(user)} replace />;
  const submit = async (e) => {
    e.preventDefault();
    if (state.busy) return;
    setState({ busy: true, error: "", sent: "" });
    try {
      if (mode === "forgot") { const r = await post("/auth/forgot-password", { email: v.email.trim() }); setState({ busy: false, error: "", sent: r.message }); return; }
      const r = mode === "mfa" ? await verifyMfa(v.token, v.code.trim()) : await login(v.email.trim(), v.password, kind === "staff" ? undefined : kind);
      if (r.mfa_required) { setV((x) => ({ ...x, token: r.mfa_token, code: "" })); go("mfa"); return; }
      nav(after(r), { replace: true });
    } catch (error) { setState({ busy: false, error: errMsg(error), sent: "" }); }
  };
  return (
    <Shell title={{ login: k.title, forgot: "Set a new password", mfa: "Enter your 6-digit code" }[mode]} kind={kind}>
      {expired && mode === "login" && <p className="mt-4 rounded-sm bg-amber-50 p-3 text-sm text-amber-900" data-testid="session-expired">You were signed out after a while. Please sign in again.</p>}
      <form onSubmit={submit} className="mt-6 space-y-4" data-testid="login-form">
        {mode !== "mfa" && <div><label className="lbl" htmlFor="email">Email</label><input id="email" type="email" autoComplete="username" autoCapitalize="none" required className="inp" value={v.email} onChange={(e) => set("email")(e.target.value)} data-testid="login-email-input" /></div>}
        {mode === "login" && <PasswordField id="pw" label="Password" value={v.password} onChange={set("password")} autoComplete="current-password" testid="login-password-input" />}
        {mode === "forgot" && <p className="text-sm text-slate-600">We send a link to this address. With it you choose a new password.</p>}
        {mode === "mfa" && <div>
          <p className="mb-3 text-sm text-slate-600">Open the authenticator app on your phone and type the code it shows for Sellandiamman Estates. If the phone is lost, use one of your recovery codes.</p>
          {IS_DEMO && <p className="mb-3 rounded-sm bg-amber-50 p-2 text-xs text-amber-900">In this preview any 6-digit code works.</p>}
          <label className="lbl" htmlFor="code">Code</label><input id="code" className="inp text-center font-mono text-lg tracking-[0.3em]" inputMode="numeric" autoComplete="one-time-code" autoFocus required maxLength={11} value={v.code} onChange={(e) => set("code")(e.target.value)} data-testid="mfa-code-input" />
        </div>}
        {state.error && <p className="text-sm text-red-700" role="alert" data-testid="login-error">{state.error}</p>}
        {state.sent && <p className="text-sm text-emerald-800" role="status" data-testid="forgot-success">{state.sent}</p>}
        <button className="btn-dark min-h-11 w-full" disabled={state.busy} data-testid="login-submit-btn">{state.busy ? "Please wait…" : { login: "Sign in", forgot: "Send the link", mfa: "Go on" }[mode]}</button>
        <button type="button" className="tap text-sm text-slate-600 underline" onClick={() => go(mode === "login" ? "forgot" : "login")} data-testid="forgot-toggle">{mode === "login" ? "I forgot my password" : "Back to sign in"}</button>
      </form>
      {mode === "login" && <div className="mt-4 space-y-2 border-t border-slate-200 pt-4 text-sm text-slate-600">
        <p>{k.note}</p>
        {kind === "staff" ? <p>Are you a customer? <Link to="/login" className="font-medium text-slate-900 underline" data-testid="customer-login-link">Customer login</Link></p> : <p><Link to="/login" className="font-medium text-slate-900 underline" data-testid="other-login-link">Choose another kind of login</Link></p>}
      </div>}
    </Shell>
  );
}

export const StaffSignIn = () => <SignIn kind="staff" />;
export function CustomerSignIn() {
  const { type } = useParams();
  if (!["tenant", "owner", "buyer", "investor"].includes(type)) return <Navigate to="/login" replace />;
  return <SignIn key={type} kind={type} />;
}

const CHOICES = [
  ["tenant", "Tenant", "I rent a home, shop or office.", "Rent and receipts, EB and water bills, deposit, repairs and cleaning"],
  ["owner", "Owner or lessor", "Sellandiamman manages, lets or sells my property.", "Rent collected, statements, bills and repairs"],
  ["buyer", "Buyer", "I am buying or looking for a home.", "Progress of your purchase, visits and papers"],
  ["investor", "Investor", "I invested in a Sellandiamman project.", "Holdings, payouts, statements and news"],
];
export function CustomerChoice() {
  useMeta({ title: "Customer login", description: "Sign in to your Sellandiamman Estates tenant, owner, buyer or investor account.", noindex: true });
  const { user } = useAuth();
  if (user) return <Navigate to={homeFor(user)} replace />;
  return (
    <Shell title="Customer login" kind="customer">
      <p className="mt-2 text-sm text-slate-600">What are you with us?</p>
      <div className="mt-5 space-y-3" data-testid="login-choices">
        {CHOICES.map(([k, title, who, sees]) => (
          <Link key={k} to={`/login/${k}`} className="group flex items-center gap-3 rounded-sm border border-slate-200 bg-white p-4 transition-colors hover:border-slate-900" data-testid={`login-choice-${k}`}>
            <span className="min-w-0 flex-1"><span className="block font-heading text-base font-semibold text-slate-900">{title}</span><span className="mt-0.5 block text-sm text-slate-700">{who}</span><span className="mt-0.5 block text-xs text-slate-500">{sees}</span></span>
            <ArrowRight size={18} className="shrink-0 text-slate-400 group-hover:text-slate-900" />
          </Link>))}
      </div>
      <p className="mt-6 text-sm text-slate-600">Our team makes your login. To get one, <Link to="/contact" className="underline">call or message your branch</Link>.</p>
    </Shell>
  );
}

export function NewPassword() {
  useMeta({ title: "Choose a password", noindex: true });
  const [params] = useSearchParams();
  const token = params.get("token") || "";
  const [v, setV] = useState({ a: "", b: "" });
  const [state, setState] = useState({ busy: false, error: "", done: null });
  const submit = async (e) => {
    e.preventDefault();
    if (state.busy) return;
    if (v.a !== v.b) { setState({ busy: false, error: "The two passwords are not the same.", done: null }); return; }
    setState({ busy: true, error: "", done: null });
    try { setState({ busy: false, error: "", done: await post("/auth/reset-password", { token, password: v.a }) }); } catch (error) { setState({ busy: false, error: errMsg(error), done: null }); }
  };
  const door = state.done?.portal ? `/login/${state.done.portal}` : "/erp/login";
  return (
    <Shell title="Choose a password" kind={state.done?.portal || "customer"}>
      {!token ? <p className="mt-4 text-sm text-slate-700">This link is not complete. Open it again from the message, or ask for a new one on the <Link to="/login" className="underline">sign-in page</Link>.</p>
        : state.done ? <div className="mt-5 space-y-5" data-testid="reset-success"><p className="text-sm text-slate-700">Your password is saved.</p><Link to={door} className="btn-dark min-h-11 w-full">Sign in</Link></div>
          : <form onSubmit={submit} className="mt-6 space-y-4">
            <PasswordField id="np1" label="New password" hint="At least 8 characters" min={8} value={v.a} onChange={(a) => setV({ ...v, a })} autoComplete="new-password" testid="reset-password-input" />
            <PasswordField id="np2" label="The same again" value={v.b} onChange={(b) => setV({ ...v, b })} autoComplete="new-password" testid="reset-password-confirm" />
            {state.error && <p className="text-sm text-red-700" role="alert">{state.error}</p>}
            <button className="btn-dark min-h-11 w-full" disabled={state.busy} data-testid="reset-submit-btn">{state.busy ? "Saving…" : "Save the password"}</button>
          </form>}
    </Shell>
  );
}
