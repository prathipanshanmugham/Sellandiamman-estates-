// Forms. A form never loses what was typed without asking, never sends twice, and says what is wrong next to the button.
import { useEffect, useId, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { Check, ChevronDown, X } from "lucide-react";
import { errMsg, uid } from "./api";
import { useDialog } from "./dialogs";
import { inr, label, options as toOptions, phoneText } from "./format";
import { useDebounced, useGet, useShared } from "./load";
import { Dialog } from "./ui/dialog";

// Where a record lives, for links and for "that one already exists"
export const RECORD_URL = {
  lead: "/erp/leads/", customer: "/erp/customers/", owner: "/erp/owners/", property: "/erp/properties/", deal: "/erp/deals/", lease: "/erp/leases/", investor: "/erp/investors/", ticket: "/erp/tickets/",
  agreement: "/erp/agreements/", inv_project: "/erp/investors/projects/", work_order: "/erp/maintenance?open=", booking: "/erp/short-stay?booking=", invoice: "/erp/finance?open=", task: "/erp/tasks?open=",
};
export const recordUrl = (kind, id) => (RECORD_URL[kind] && id ? `${RECORD_URL[kind]}${id}` : null);

// ---------- Choosing a record by typing a few letters ----------
const row = (title, sub) => ({ title, sub });
const FINDERS = {
  property: { path: "/properties", show: (p) => row(p.title, [p.code, p.locality, p.city].filter(Boolean).join(" · ")), what: "property" },
  home: { path: "/short-stay/units", all: true, show: (p) => row(p.title, [p.code, p.locality].filter(Boolean).join(" · ")), what: "home" },
  owner: { path: "/owners", show: (o) => row(o.name, `${o.code} · ${phoneText(o.phone)}`), what: "owner" },
  customer: { path: "/customers", show: (c) => row(c.name, `${c.code} · ${phoneText(c.phone)}`), what: "customer" },
  lead: { path: "/leads", show: (l) => row(l.name, `${l.code} · ${phoneText(l.phone)}`), what: "enquiry" },
  deal: { path: "/deals", show: (d) => row(d.title, `${d.code} · ${label(d.stage)}`), what: "deal" },
  lease: { path: "/leases", show: (l) => row(l.tenant_name, `${l.code} · ${l.property_title}`), what: "lease" },
  investor: { path: "/investors", show: (i) => row(i.name, `${i.code} · ${phoneText(i.phone)}`), what: "investor" },
  project: { path: "/inv-projects", all: true, show: (p) => row(p.name, `${p.code} · ${label(p.status)}`), what: "project" },
  vendor: { path: "/vendors", all: true, show: (v) => row(v.name, `${label(v.trade)} · ${phoneText(v.phone)}`), what: "vendor" },
  staff: { path: "/users/lite", all: true, kept: true, show: (u) => row(u.name, u.role_label || label(u.role)), what: "person" },
  invoice: { path: "/invoices", show: (i) => row(i.customer_name, `${i.number} · ${inr(i.total)}`), what: "invoice" },
};

/** kind: one of the finders; text: what to show for a value that is already set; params: more filters for the list. */
export function Finder({ id, kind, value, text, onChange, params, only, required, placeholder, disabled, testid }) {
  const f = FINDERS[kind];
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const [chosen, setChosen] = useState(null);
  const typed = useDebounced(q, 250);
  const paged = useGet(f.path, { ...params, ...(f.all ? {} : { q: typed, limit: 20 }) }, { skip: !open || f.kept });
  const people = useShared(f.kept && open ? f.path : null, null);
  const source = f.kept ? people : paged.data;
  const rows = useMemo(() => {
    let list = (Array.isArray(source) ? source : source?.items) || [];
    if (only) list = list.filter(only);
    if (f.all) { const w = q.trim().toLowerCase(); if (w) list = list.filter((r) => { const s = f.show(r); return `${s.title} ${s.sub}`.toLowerCase().includes(w); }); }
    return list.slice(0, 40);
  }, [source, only, q, f]);
  const now = value ? (chosen?.id === value ? f.show(chosen).title : text || "Chosen") : "";
  const take = (r) => { setChosen(r); setOpen(false); setQ(""); onChange(r?.id || null, r); };
  if (!open) {
    return (
      <div className="relative">
        <button type="button" id={id} disabled={disabled} className={`inp flex items-center justify-between gap-2 text-left ${now ? "" : "!text-slate-500"}`} onClick={() => setOpen(true)} data-testid={testid}><span className="truncate">{now || placeholder || `Choose a ${f.what}…`}</span><ChevronDown size={15} className="shrink-0 text-slate-400" /></button>
        {value && !required && !disabled && <button type="button" className="absolute right-7 top-1/2 -translate-y-1/2 p-1.5 text-slate-400 hover:text-slate-700" onClick={() => take(null)} aria-label="Clear"><X size={14} /></button>}
      </div>
    );
  }
  const waiting = f.kept ? !people : paged.loading;
  return (
    <div className="rounded-sm border border-slate-900" onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); setOpen(false); } if (e.key === "Enter") { e.preventDefault(); if (rows[0] && !waiting) take(rows[0]); } }}>
      <div className="flex items-center"><input id={id} autoFocus className="w-full bg-transparent px-3 py-2 text-sm outline-none" value={q} onChange={(e) => setQ(e.target.value)} placeholder={`Type a name or number…`} aria-label={`Find a ${f.what}`} data-testid={testid && `${testid}-search`} /><button type="button" className="p-2 text-slate-500" onClick={() => setOpen(false)} aria-label="Close the list"><X size={15} /></button></div>
      <ul className="max-h-60 overflow-y-auto border-t border-slate-200" role="listbox">
        {rows.map((r) => { const s = f.show(r); return <li key={r.id}><button type="button" className="flex w-full items-start gap-2 px-3 py-2.5 text-left hover:bg-slate-50" onClick={() => take(r)} data-testid={testid && `${testid}-option`}><span className="min-w-0 flex-1"><span className="block truncate text-sm text-slate-900">{s.title}</span><span className="block truncate text-xs text-slate-500">{s.sub}</span></span>{r.id === value && <Check size={15} className="mt-0.5 shrink-0" />}</button></li>; })}
        {!rows.length && <li className="px-3 py-4 text-center text-sm text-slate-500">{waiting ? "Looking…" : paged.error ? errMsg(paged.error) : "Nothing found"}</li>}
      </ul>
    </div>
  );
}

// ---------- One field ----------
const option = (o) => <option key={o.value} value={o.value} disabled={o.disabled}>{o.label}</option>;
/** f: {name, label, type, required, options (a choice may have a group), hint, full, when(v), min, max, step, rows, placeholder, kind, text, params, only, readOnly, prefix} */
export function Field({ f, value, onChange, values }) {
  const auto = useId();
  const id = `fld-${f.name}-${auto}`;
  const test = `field-${f.name}`;
  const base = { id, className: "inp", "data-testid": test, required: f.required, disabled: f.readOnly, placeholder: f.placeholder, autoComplete: f.autoComplete || "off" };
  const list = typeof f.options === "function" ? f.options(values || {}) : f.options;
  let el;
  if (f.type === "checkbox") {
    return <div className="self-center sm:col-span-2"><label className="tap flex items-start gap-2.5 py-1 text-sm text-slate-800"><input type="checkbox" className="mt-0.5 h-4 w-4 shrink-0" checked={!!value} disabled={f.readOnly} onChange={(e) => onChange(e.target.checked)} data-testid={test} /><span>{f.label}{f.hint && <span className="block text-xs text-slate-500">{f.hint}</span>}</span></label></div>;
  }
  if (f.type === "ticks") {
    const on = value || [];
    return (
      <fieldset className="sm:col-span-2" data-testid={test}><legend className="lbl">{f.label}{f.required && " *"}</legend>
        <div className="flex flex-wrap gap-x-5 gap-y-1">{toOptions(list || []).map((o) => <label key={o.value} className="tap flex items-center gap-2 text-sm"><input type="checkbox" className="h-4 w-4" checked={on.includes(o.value)} onChange={(e) => onChange(e.target.checked ? [...on, o.value] : on.filter((x) => x !== o.value))} />{o.label}</label>)}</div>
        {f.hint && <p className="hint">{f.hint}</p>}
      </fieldset>
    );
  }
  if (f.type === "find") el = <Finder id={id} kind={f.kind} value={value} text={f.text} params={f.params} only={f.only} required={f.required} disabled={f.readOnly} placeholder={f.placeholder} testid={test} onChange={onChange} />;
  else if (f.type === "select") {
    const all = toOptions(list || []);
    const known = all.some((o) => String(o.value) === String(value ?? ""));
    el = (
      <select {...base} value={known ? value : ""} onChange={(e) => onChange(e.target.value)}>
        {!known || !f.required ? <option value="" disabled={f.required}>{f.empty || (f.required ? "Choose…" : "Not set")}</option> : null}
        {all.some((o) => o.group) ? [...new Set(all.map((o) => o.group))].map((g) => <optgroup key={g} label={g}>{all.filter((o) => o.group === g).map(option)}</optgroup>) : all.map(option)}
      </select>
    );
  } else if (f.type === "textarea") el = <textarea rows={f.rows || 3} {...base} maxLength={f.max} value={value ?? ""} onChange={(e) => onChange(e.target.value)} />;
  else if (f.type === "file") el = <input type="file" {...base} className="inp !py-1.5 file:mr-3 file:border-0 file:bg-slate-100 file:px-3 file:py-1.5 file:text-sm" accept={f.accept} multiple={f.multiple} onChange={(e) => onChange(f.multiple ? [...e.target.files] : e.target.files[0] || null)} />;
  else {
    const number = f.type === "number" || f.type === "money";
    el = <input {...base} type={number ? "number" : f.type || "text"} inputMode={number ? "decimal" : f.type === "tel" ? "tel" : undefined} step={number ? f.step || "any" : undefined} min={f.min} max={number || f.type === "date" ? f.max : undefined} maxLength={!number && f.type !== "date" ? f.max : undefined}
      value={value ?? ""} onChange={(e) => onChange(e.target.value)} onWheel={number ? (e) => e.currentTarget.blur() : undefined} />;
    if (f.type === "money") el = <div className="relative"><span className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-sm text-slate-500">₹</span><div className="[&>input]:!pl-7">{el}</div></div>;
  }
  return <div className={`min-w-0 ${f.full || f.type === "textarea" ? "sm:col-span-2" : ""}`}><label className="lbl" htmlFor={id}>{f.label}{f.required && " *"}</label>{el}{f.hint && <p className="hint">{typeof f.hint === "function" ? f.hint(values || {}) : f.hint}</p>}</div>;
}

/** Fields side by side on a computer, one under the other on a phone. */
export function Fields({ fields, values, set }) {
  return <div className="grid gap-x-4 gap-y-3.5 sm:grid-cols-2">{fields.filter((f) => f && (!f.when || f.when(values))).map((f) => f.type === "note" ? <p key={f.name || f.label} className="rounded-sm bg-slate-50 px-3 py-2 text-sm text-slate-600 sm:col-span-2">{typeof f.label === "function" ? f.label(values) : f.label}</p> : <Field key={f.name} f={f} value={values[f.name]} values={values} onChange={(x, record) => set(f.name, x, record)} />)}</div>;
}

/** The values as the server wants them: numbers as numbers, blanks left out (new) or cleared (editing), only what changed when editing. */
export function clean(fields, values, initial = null) {
  const out = {};
  fields.filter((f) => f && f.type !== "note" && !f.readOnly && (!f.when || f.when(values))).forEach((f) => {
    let v = values[f.name];
    if (typeof v === "string" && f.type !== "password") v = v.trim();
    if (f.type === "number" || f.type === "money") v = v === "" || v == null ? null : Number(v);
    if (v === "" || v === undefined) v = null;
    if (initial) { const was = initial[f.name] === "" || initial[f.name] === undefined ? null : initial[f.name]; if (JSON.stringify(v) !== JSON.stringify(was)) out[f.name] = v; } else if (v !== null) out[f.name] = v;
  });
  return out;
}

export function FormError({ error }) {
  if (!error) return null;
  const to = error.existing && recordUrl(error.existing.kind, error.existing.id);
  return <div className="rounded-sm border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-900" role="alert" data-testid="form-error">{errMsg(error)}{error.status === 0 && " What you typed is still here."}{to && <Link to={to} className="ml-1 font-semibold underline" data-testid="open-existing">Open it</Link>}</div>;
}

/** Holds a form's values, whether they changed, and one key for the whole time it is open: sending the same form again
    after a lost connection does not save it twice. */
export function useForm(initial = {}) {
  const [values, setValues] = useState(initial);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const start = useRef(initial);
  const once = useRef(uid());
  const reset = (next = {}) => { start.current = next; once.current = uid(); setValues(next); setError(null); };
  const send = async (fn) => {
    if (busy) return undefined;
    setBusy(true); setError(null);
    try { const r = await fn(once.current); once.current = uid(); return r === undefined ? true : r; } catch (e) { setError(e); return undefined; } finally { setBusy(false); }
  };
  return { values, setValues, set: (name, v) => setValues((s) => ({ ...s, [name]: v })), initial: start.current, changed: JSON.stringify(values) !== JSON.stringify(start.current), error, setError, busy, reset, send };
}

/** A form in a window. onSubmit(values, once) saves; when it fails the window stays open with everything in it.
    edit: only what changed is sent. children(values, patch) adds something under the fields. */
export function FormDialog({ open, onClose, title, note, fields, initial = {}, edit = false, onSubmit, submitLabel = "Save", children, wide, tone, onValues, ignore = [] }) {
  const f = useForm(initial);
  const { confirm } = useDialog();
  const was = useRef(false);
  useEffect(() => { if (open && !was.current) f.reset(initial); was.current = open; }, [open]); // eslint-disable-line react-hooks/exhaustive-deps
  const list = typeof fields === "function" ? fields(f.values) : fields;
  const patch = (change) => f.setValues((s) => ({ ...s, ...change }));
  const set = (name, v, record) => f.setValues((s) => { const next = { ...s, [name]: v }; return { ...next, ...(onValues?.(next, name, record) || {}) }; });
  // `ignore`: values the form works out itself, which are no reason to ask before closing
  const typed = () => Object.keys(f.values).some((k) => !ignore.includes(k) && JSON.stringify(f.values[k] ?? "") !== JSON.stringify(f.initial[k] ?? ""));
  const close = async () => {
    if (f.busy) return;
    if (!typed() || await confirm({ title: "Close without saving?", body: "What you typed will be lost.", okLabel: "Close", cancelLabel: "Keep editing", tone: "danger" })) onClose();
  };
  const submit = async (e) => {
    e.preventDefault();
    const missing = list.find((x) => x && x.required && (!x.when || x.when(f.values)) && ["find", "select", "ticks", "file"].includes(x.type) && (Array.isArray(f.values[x.name]) ? !f.values[x.name].length : f.values[x.name] == null || f.values[x.name] === ""));
    if (missing) return f.setError(new Error(`${missing.label}: please choose one.`));
    const out = clean(list, f.values, edit ? f.initial : null);
    if (edit && !Object.keys(out).length && !children) return onClose();
    const r = await f.send((once) => onSubmit(out, once, f.values));
    return r === undefined ? undefined : onClose();
  };
  return (
    <Dialog open={open} onClose={close} title={title} note={note} wide={wide ?? list.length > 10}>
      <form onSubmit={submit} className="space-y-4" data-testid="form-dialog">
        <Fields fields={list} values={f.values} set={set} />
        {children?.(f.values, patch)}
        <FormError error={f.error} />
        <div className="form-end"><button type="button" className="btn-line" onClick={close}>Cancel</button><button className={tone === "danger" ? "btn-danger" : "btn-dark"} disabled={f.busy} data-testid="form-submit-btn">{f.busy ? "Saving…" : submitLabel}</button></div>
      </form>
    </Dialog>
  );
}

/** One window at a time on a page: const w = useWindow(); w.open("rent", row); <FormDialog {...w.is("rent")} .../> */
export function useWindow() {
  const [now, setNow] = useState(null);
  const last = useRef(null);
  if (now) last.current = now;
  return { open: (name, data) => setNow({ name, data }), close: () => setNow(null), name: now?.name, data: (now || last.current)?.data, is: (name) => ({ open: now?.name === name, onClose: () => setNow(null) }) };
}

export const staffFor = (module) => (u) => !u.works_on || u.works_on.includes(module);
