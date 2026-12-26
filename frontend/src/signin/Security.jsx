// Password, 2-step sign-in and signed-in devices: the same for staff and customers.
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { ShieldCheck } from "lucide-react";
import { errMsg, post } from "../shared/api";
import { IS_DEMO } from "../shared/base";
import { act, toast } from "../shared/dialogs";
import { FormDialog, FormError, useForm, useWindow } from "../shared/form";
import { fmtDateTime } from "../shared/format";
import { copyText } from "../shared/links";
import { useGet } from "../shared/load";
import { useMeta } from "../shared/meta";
import { useAuth } from "../shared/session";
import { Badge, Do, Load, Section } from "../shared/view";
import { Shell } from "./Shell";
import { PasswordField } from "./SignIn";

const picture = (svg) => `data:image/svg+xml;base64,${btoa(unescape(encodeURIComponent(svg)))}`;

export function TwoStep({ onDone }) {
  const [s, setS] = useState(null);
  const [code, setCode] = useState("");
  const [recovery, setRecovery] = useState(null);
  const [error, setError] = useState("");
  const start = async () => { setError(""); try { setS(await post("/auth/mfa/setup")); } catch (e) { setError(errMsg(e)); } };
  const finish = async (e) => { e.preventDefault(); setError(""); try { setRecovery((await post("/auth/mfa/enable", { code })).recovery_codes); } catch (x) { setError(errMsg(x)); } };
  if (recovery) {
    return (
      <div className="space-y-4" data-testid="mfa-recovery">
        <p className="text-sm font-semibold text-emerald-800">2-step sign-in is on.</p>
        <p className="text-sm text-slate-600">Keep these recovery codes somewhere safe, not only on this phone. Each one signs you in once if the phone is lost.</p>
        <ul className="grid grid-cols-2 gap-2 rounded-sm bg-slate-50 p-4 font-mono text-sm">{recovery.map((c) => <li key={c}>{c}</li>)}</ul>
        <div className="flex gap-2"><button type="button" className="btn-line btn-sm" onClick={async () => { if (await copyText(recovery.join("\n"))) toast.success("Codes copied"); }}>Copy the codes</button><button type="button" className="btn-dark btn-sm" onClick={onDone} data-testid="mfa-done-btn">I have saved them</button></div>
      </div>
    );
  }
  if (!s) {
    return <div className="space-y-3"><p className="text-sm text-slate-600">After your password you also type a 6-digit code from an app on your phone, such as Google Authenticator or Microsoft Authenticator. Both are free.</p>{error && <p className="text-sm text-red-700" role="alert">{error}</p>}<Do className="btn-dark btn-sm" onClick={start} data-testid="mfa-start-btn">Set it up</Do></div>;
  }
  return (
    <form onSubmit={finish} className="space-y-4" data-testid="mfa-setup">
      <ol className="list-decimal space-y-1.5 pl-5 text-sm text-slate-700"><li>Open the authenticator app and add an account.</li><li>Scan this square, or type the key under it.</li><li>Type the 6-digit code the app shows.</li></ol>
      <img src={picture(s.qr_svg)} alt="Code to scan with your authenticator app" className="h-44 w-44 border border-slate-200 bg-white p-2" data-testid="mfa-qr" />
      <p className="break-all font-mono text-sm" data-testid="mfa-secret">{s.secret.replace(/(.{4})/g, "$1 ").trim()} <button type="button" className="tap ml-1 font-sans text-xs underline" onClick={async () => { if (await copyText(s.secret)) toast.success("Key copied"); }}>Copy</button></p>
      {IS_DEMO && <p className="rounded-sm bg-amber-50 p-2 text-xs text-amber-900">Codes are not checked in this preview: any 6 digits work.</p>}
      <div className="max-w-[14rem]"><label className="lbl" htmlFor="mfa-code">Code from the app</label><input id="mfa-code" className="inp text-center font-mono text-lg tracking-[0.3em]" inputMode="numeric" autoComplete="one-time-code" maxLength={6} value={code} onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))} data-testid="mfa-enable-code" /></div>
      {error && <p className="text-sm text-red-700" role="alert">{error}</p>}
      <button className="btn-dark btn-sm" disabled={code.length < 6} data-testid="mfa-enable-btn">Switch it on</button>
    </form>
  );
}

/** Shown before anything else to people whose role asks for the second step. */
export function TwoStepFirst() {
  useMeta({ title: "Set up 2-step sign-in", noindex: true });
  const { refresh, logout } = useAuth();
  const nav = useNavigate();
  return (
    <Shell title="Set up 2-step sign-in">
      <p className="mt-3 text-sm text-slate-600">Your role needs a code from your phone at each sign-in. It takes about a minute.</p>
      <div className="mt-6"><TwoStep onDone={async () => { await refresh(); nav("/erp", { replace: true }); }} /></div>
      <button type="button" className="tap mt-6 text-sm text-slate-600 underline" onClick={async () => { await logout(); nav("/erp/login"); }}>Sign out</button>
    </Shell>
  );
}

function NewPasswordForm({ onDone }) {
  const f = useForm({ current_password: "", new_password: "", again: "" });
  const save = async (e) => {
    e.preventDefault();
    const { again, ...body } = f.values;
    if (again !== body.new_password) { f.setError(new Error("The two new passwords are not the same.")); return; }
    if (await f.send(() => post("/auth/change-password", body))) { toast.success("Password changed. Your other devices were signed out."); f.reset({ current_password: "", new_password: "", again: "" }); onDone(); }
  };
  return (
    <form onSubmit={save} className="space-y-3">
      <PasswordField id="cp-cur" label="Password now" value={f.values.current_password} onChange={(x) => f.set("current_password", x)} autoComplete="current-password" testid="current-password-input" />
      <div className="grid gap-3 sm:grid-cols-2"><PasswordField id="cp-new" label="New password" hint="At least 8 characters" min={8} value={f.values.new_password} onChange={(x) => f.set("new_password", x)} autoComplete="new-password" testid="new-password-input" />
        <PasswordField id="cp-conf" label="The new one again" value={f.values.again} onChange={(x) => f.set("again", x)} autoComplete="new-password" testid="confirm-password-input" /></div>
      <FormError error={f.error} />
      <button className="btn-dark btn-sm" disabled={f.busy || !f.values.current_password || !f.values.new_password} data-testid="change-password-btn">{f.busy ? "Saving…" : "Change the password"}</button>
    </form>
  );
}

const device = (ua = "") => {
  const os = /iPhone|iPad/.test(ua) ? "iPhone or iPad" : /Android/.test(ua) ? "Android phone" : /Windows/.test(ua) ? "Windows computer" : /Mac OS/.test(ua) ? "Mac" : /Linux/.test(ua) ? "Linux computer" : "Another device";
  const app = /Edg\//.test(ua) ? "Edge" : /SamsungBrowser/.test(ua) ? "Samsung Internet" : /Chrome\//.test(ua) ? "Chrome" : /Firefox\//.test(ua) ? "Firefox" : /Safari\//.test(ua) ? "Safari" : "";
  return app ? `${os}, ${app}` : os;
};

export function SecuritySections() {
  const { user, refresh } = useAuth();
  const [setup, setSetup] = useState(false);
  const win = useWindow();
  const sessions = useGet("/auth/sessions");
  return (
    <>
      <Section title="Password" testid="password-section"><NewPasswordForm onDone={sessions.reload} /></Section>
      <Section title="2-step sign-in" testid="mfa-section" actions={<Badge v={user.mfa_enabled ? "on" : "off"} tone={user.mfa_enabled ? "green" : "amber"} testid="mfa-status" />}>
        {user.mfa_enabled && !setup ? <div className="space-y-3"><p className="flex items-start gap-2 text-sm text-slate-700"><ShieldCheck size={17} className="mt-0.5 shrink-0 text-emerald-700" />A code from your phone is asked for at every sign-in. If the phone is lost and you have no recovery code, an administrator can reset it.</p><button type="button" className="btn-line btn-sm" onClick={() => win.open("off")} data-testid="mfa-disable-btn">Switch it off</button></div>
          : setup ? <TwoStep onDone={async () => { await refresh(); setSetup(false); sessions.reload(); }} />
            : <div className="space-y-3"><p className="text-sm text-slate-600">With this on, nobody can use your account with the password alone.</p><button type="button" className="btn-dark btn-sm" onClick={() => setSetup(true)} data-testid="mfa-open-setup">Set it up</button></div>}
      </Section>
      <Section title="Where you are signed in" testid="sessions-section" note="Changing your password signs the others out.">
        <Load of={sessions} compact>{(rows) => <ul className="divide-y divide-slate-100">{rows.map((s, i) => <li key={i} className="flex items-center justify-between gap-2 py-2.5 text-sm"><span className="min-w-0"><span className="block text-slate-800">{device(s.user_agent)}</span><span className="text-xs text-slate-500">since {fmtDateTime(s.created_at)}{s.ip ? ` · ${s.ip}` : ""}</span></span>{s.current && <Badge v="this device" tone="green" />}</li>)}</ul>}</Load>
      </Section>
      <FormDialog {...win.is("off")} title="Switch 2-step sign-in off?" tone="danger" submitLabel="Switch it off" fields={[{ name: "password", label: "Your password", type: "password", required: true, autoComplete: "current-password" }, { name: "code", label: "Code from the app", required: true, max: 11 }]} onSubmit={async (v) => { await post("/auth/mfa/disable", v); await act(refresh, "2-step sign-in is off"); }} />
    </>
  );
}
