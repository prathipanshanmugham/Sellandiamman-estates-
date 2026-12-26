// Adding or changing a saved login. Secret notes and details are read first; until then nothing can be saved over them.
import { useEffect, useMemo, useState } from "react";
import { Eye, EyeOff, Plus, Trash2, Wand2 } from "lucide-react";
import { patch, post } from "../../../shared/api";
import { act, useDialog } from "../../../shared/dialogs";
import { Field, Finder, FormError, useForm } from "../../../shared/form";
import { options } from "../../../shared/format";
import { useShared } from "../../../shared/load";
import { useAuth } from "../../../shared/session";
import { ErrorBox, Modal } from "../../../shared/view";
import { useVault } from "./lock";
import { newPassword, strength } from "./passwords";

const EMPTY = { preset: "", title: "", category: "", url: "", username: "", password: "", totp_secret: "", drop_totp: false, notes: "", fields: [], share_roles: [], share_users: [], rotate_days: 0, property_id: null };
const REMIND = options([["0", "Never"], ["30", "Month"], ["90", "3 months"], ["180", "6 months"], ["365", "Year"]]);
const ALWAYS = ["super_admin", "director"]; // these see every login anyway

function start(it) {
  return { ...EMPTY, title: it.title, category: it.category, url: it.url || "", username: it.username || "", rotate_days: it.rotate_days || 0, share_roles: it.share_roles || [], share_users: it.share_users || [], property_id: it.property_ids?.[0] || null,
    fields: (it.fields_public || []).map((f) => ({ label: f.label, value: f.value, secret: false })) };
}

export default function EntryForm({ item, meta, onClose, onDone }) {
  const { can } = useAuth();
  const { confirm } = useDialog();
  const { withVault } = useVault();
  const people = useShared("/users/lite", []);
  const f = useForm(item ? start(item) : EMPTY);
  const v = f.values;
  const [show, setShow] = useState(false);
  const needs = !!item && (item.has_notes || item.secret_labels?.length > 0);
  const [read, setRead] = useState(needs ? "reading" : "ready"); // reading, ready, failed
  const [why, setWhy] = useState(null);

  const readSecrets = async () => {
    setRead("reading");
    try {
      const ask = (field) => withVault(() => post(`/vault/items/${item.id}/reveal`, { field })).then((r) => { if (!r) throw new Error("Unlock the passwords to change this login."); return r.value; });
      const notes = item.has_notes ? await ask("notes") : "";
      const secret = [];
      for (const l of item.secret_labels || []) secret.push({ label: l, value: await ask(`field:${l}`), secret: true }); // eslint-disable-line no-await-in-loop
      const all = start(item);
      f.reset({ ...all, notes, fields: [...all.fields, ...secret] });
      setRead("ready");
    } catch (e) { setWhy(e); setRead("failed"); }
  };
  useEffect(() => { if (needs) readSecrets(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const preset = meta.presets.find((p) => p.key === v.preset);
  const choose = (key) => { const p = meta.presets.find((x) => x.key === key); f.setValues((s) => ({ ...s, preset: key, title: s.title || p.name, url: p.url || "", category: p.category, rotate_days: p.rotate_days || 0, fields: s.fields.some((x) => x.value) ? s.fields : (p.fields || []).map((l) => ({ label: l, value: "", secret: false })) })); };
  const detail = (i, change) => f.set("fields", v.fields.map((x, j) => (j === i ? { ...x, ...change } : x)));
  const flip = (k, x) => f.set(k, v[k].includes(x) ? v[k].filter((y) => y !== x) : [...v[k], x]);
  const s = strength(v.password);
  const others = useMemo(() => people.filter((u) => !ALWAYS.includes(u.role) && meta.roles.some((r) => r.key === u.role)), [people, meta]);

  const close = async () => { if (!f.busy && (!f.changed || await confirm({ title: "Close without saving?", body: "What you typed will be lost.", okLabel: "Close", cancelLabel: "Keep editing", tone: "danger" }))) onClose(); };
  const save = async (e) => {
    e.preventDefault();
    const was = f.initial;
    const now = { title: v.title.trim(), category: v.category || null, url: v.url.trim() || null, username: v.username.trim() || null, notes: v.notes || null, rotate_days: Number(v.rotate_days || 0), share_roles: v.share_roles, share_users: v.share_users,
      property_ids: v.property_id ? [v.property_id] : [], fields: v.fields.filter((x) => x.label.trim()).map((x) => ({ label: x.label.trim(), value: x.value, secret: !!x.secret })) };
    const KEY = { property_ids: "property_id" };
    const body = item ? Object.fromEntries(Object.entries(now).filter(([k]) => JSON.stringify(v[KEY[k] || k]) !== JSON.stringify(was[KEY[k] || k]))) : { ...now, preset: v.preset || "other" };
    if (v.password) body.password = v.password;
    if (v.totp_secret) body.totp_secret = v.totp_secret.trim();
    else if (v.drop_totp) body.totp_secret = null;
    if (item && !Object.keys(body).length) { onClose(); return; }
    const r = await f.send((once) => withVault(() => (item ? patch(`/vault/items/${item.id}`, body) : post("/vault/items", body, { once }))).then((x) => { if (!x) throw new Error("Unlock the passwords to save."); return x; }));
    if (r) { act(async () => true, item ? "Saved" : "Login added"); onDone(); onClose(); }
  };
  const text = (name, label, more = {}) => <Field f={{ name, label, ...more }} value={v[name]} values={v} onChange={(x) => f.set(name, x)} />;
  return (
    <Modal open onClose={close} title={item ? `Change ${item.title}` : "Add a login"} wide>
      {read === "failed" && <ErrorBox error={why} onRetry={readSecrets} className="mb-4" />}
      <form onSubmit={save} className="space-y-5" data-testid="vault-form">
        <fieldset disabled={read !== "ready"} className="space-y-5 disabled:opacity-60">
          {!item && <div><label className="lbl" htmlFor="v-preset">What is it for? *</label><select id="v-preset" className="inp" required value={v.preset} onChange={(e) => choose(e.target.value)} data-testid="vault-preset"><option value="" disabled>Choose…</option>{meta.categories.map((c) => { const list = meta.presets.filter((p) => p.category === c.key); return list.length > 0 && <optgroup key={c.key} label={c.label}>{list.map((p) => <option key={p.key} value={p.key}>{p.name}</option>)}</optgroup>; })}</select></div>}
          <div className="grid gap-x-4 gap-y-3.5 sm:grid-cols-2">
            {text("title", "Name", { required: true, max: 80, placeholder: "Airbnb, Thindal guest house" })}
            {text("url", "Website", { placeholder: "https://" })}
            {text("username", "Login name", { placeholder: preset?.hint || "Email, mobile or user ID" })}
            <div><label className="lbl" htmlFor="v-pw">Password</label>
              <div className="flex gap-1"><input id="v-pw" type={show ? "text" : "password"} autoComplete="new-password" className="inp font-mono" value={v.password} placeholder={item?.has_password ? "Blank: it stays the same" : ""} onChange={(e) => f.set("password", e.target.value)} data-testid="vault-pw" />
                <button type="button" className="btn-line btn-sm" onClick={() => setShow(!show)} aria-label={show ? "Hide it" : "Show it"}>{show ? <EyeOff size={15} /> : <Eye size={15} />}</button><button type="button" className="btn-line btn-sm" onClick={() => { f.set("password", newPassword()); setShow(true); }} aria-label="Make a strong password" title="Make a strong password" data-testid="vault-generate"><Wand2 size={15} /></button></div>
              {s && <div className="mt-1.5 flex items-center gap-2"><div className="h-1.5 flex-1 overflow-hidden rounded-full bg-slate-100"><div className={`h-full ${s[1]}`} style={{ width: `${s[2]}%` }} /></div><span className="text-xs text-slate-600">{s[0]}</span></div>}</div>
            <div>{text("totp_secret", "Key for 2-step codes", { placeholder: item?.has_totp ? "Saved. Paste a new one to replace it" : "Key, or otpauth:// link", hint: "Then the team gets the 6-digit code here, not from one person's phone." })}{item?.has_totp && <label className="tap mt-1 flex items-center gap-2 text-sm"><input type="checkbox" checked={v.drop_totp} onChange={(e) => f.set("drop_totp", e.target.checked)} />Remove the saved key</label>}</div>
            {text("rotate_days", "Remind us to change the password every", { type: "select", required: true, options: REMIND })}
          </div>
          <div><p className="lbl">Other details</p>
            <div className="space-y-2">{v.fields.map((x, i) => (
              <div key={i} className="grid grid-cols-[minmax(0,1fr)_auto] gap-2 rounded-sm bg-slate-50 p-2 sm:grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)_auto_auto] sm:items-center">
                <input className="inp col-span-2 sm:col-span-1" placeholder="Property ID" value={x.label} onChange={(e) => detail(i, { label: e.target.value })} aria-label="Name of the detail" /><input className="inp col-span-2 sm:col-span-1" type={x.secret && !show ? "password" : "text"} autoComplete="off" value={x.value} onChange={(e) => detail(i, { value: e.target.value })} aria-label="Value" />
                <label className="tap flex items-center gap-2 text-sm"><input type="checkbox" checked={!!x.secret} onChange={(e) => detail(i, { secret: e.target.checked })} />Keep hidden</label><button type="button" className="justify-self-end p-2 text-slate-500 hover:text-red-700" onClick={() => f.set("fields", v.fields.filter((_, j) => j !== i))} aria-label="Remove this detail"><Trash2 size={15} /></button>
              </div>))}</div>
            <button type="button" className="btn-line btn-sm mt-2" onClick={() => f.set("fields", [...v.fields, { label: "", value: "", secret: false }])}><Plus size={14} />Add a detail</button></div>
          {text("notes", "Hidden notes", { type: "textarea", placeholder: "Recovery phone, security questions, whom to call" })}
          <div className="grid gap-4 sm:grid-cols-2">
            <fieldset><legend className="lbl">Who may use it</legend><div className="flex flex-wrap gap-x-4 gap-y-1">{meta.roles.filter((r) => !ALWAYS.includes(r.key)).map((r) => <label key={r.key} className="tap flex items-center gap-2 text-sm"><input type="checkbox" checked={v.share_roles.includes(r.key)} onChange={() => flip("share_roles", r.key)} data-testid={`vault-share-${r.key}`} />{r.label}</label>)}</div><p className="hint">You, directors and administrators always can.</p></fieldset>
            <fieldset><legend className="lbl">Or only these people</legend><div className="max-h-40 overflow-y-auto rounded-sm border border-slate-200 px-3 py-1.5">{others.map((u) => <label key={u.id} className="tap flex items-center gap-2 py-0.5 text-sm"><input type="checkbox" checked={v.share_users.includes(u.id)} onChange={() => flip("share_users", u.id)} />{u.name}<span className="text-xs text-slate-500">{u.role_label}</span></label>)}{!others.length && <p className="py-2 text-sm text-slate-500">Nobody else yet.</p>}</div></fieldset>
          </div>
          {can("properties") && <div className="sm:w-1/2"><p className="lbl">Belongs to a property</p><Finder kind="property" value={v.property_id} onChange={(id) => f.set("property_id", id)} placeholder="No, the whole company" text="The chosen property" /></div>}
        </fieldset>
        <FormError error={f.error} />
        <div className="grid grid-cols-2 gap-2 border-t border-slate-100 pt-4 sm:flex sm:justify-end"><button type="button" className="btn-line" onClick={close}>Cancel</button><button className="btn-dark" disabled={f.busy || read !== "ready"} data-testid="vault-save">{f.busy ? "Saving…" : read === "reading" ? "Reading…" : "Save"}</button></div>
      </form>
    </Modal>
  );
}
