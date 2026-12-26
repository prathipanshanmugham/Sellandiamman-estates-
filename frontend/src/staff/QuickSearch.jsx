// Finds a person, a home, a lease or a page from anywhere (press /).
import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Search, X } from "lucide-react";
import { get } from "../shared/api";
import { inr, label, phoneText } from "../shared/format";
import { useDebounced } from "../shared/load";
import { useAuth } from "../shared/session";
import { menuFor } from "./menu";

const LOOK = [
  ["customers", "/customers", "Customer", (r) => [r.name, `${r.code} · ${phoneText(r.phone)}`, `/erp/customers/${r.id}`]],
  ["leads", "/leads", "Enquiry", (r) => [r.name, `${r.code} · ${label(r.stage)}`, `/erp/leads/${r.id}`]],
  ["properties", "/properties", "Property", (r) => [r.title, `${r.code} · ${r.locality}`, `/erp/properties/${r.id}`]],
  ["owners", "/owners", "Owner", (r) => [r.name, `${r.code} · ${phoneText(r.phone)}`, `/erp/owners/${r.id}`]],
  ["leases", "/leases", "Lease", (r) => [r.tenant_name, `${r.code} · ${r.property_title}`, `/erp/leases/${r.id}`]],
  ["deals", "/deals", "Deal", (r) => [r.title, `${r.code} · ${label(r.stage)}`, `/erp/deals/${r.id}`]],
  ["shortstay", "/bookings", "Booking", (r) => [r.guest_name, `${r.code} · ${r.property_title}`, `/erp/short-stay?booking=${r.id}`]],
  ["maintenance", "/tickets", "Request", (r) => [r.title, `${r.code} · ${label(r.status)}`, `/erp/tickets/${r.id}`]],
  ["finance", "/invoices", "Invoice", (r) => [r.customer_name, `${r.number} · ${inr(r.total)}`, `/erp/finance?open=${r.id}`]],
];

export function QuickSearch({ onClose }) {
  const nav = useNavigate();
  const { can } = useAuth();
  const [q, setQ] = useState("");
  const [found, setFound] = useState([]);
  const [busy, setBusy] = useState(false);
  const [at, setAt] = useState(0);
  const typed = useDebounced(q.trim(), 250);
  const list = useRef(null);
  useEffect(() => {
    setAt(0);
    if (typed.length < 2) { setFound([]); setBusy(false); return undefined; }
    const stop = new AbortController();
    setBusy(true);
    Promise.all(LOOK.filter(([m]) => can(m)).map(([, path, kind, show]) => get(path, { q: typed, limit: 5 }, { signal: stop.signal }).then((d) => d.items.map((r) => { const [title, sub, to] = show(r); return { kind, title, sub, to }; }), () => [])))
      .then((all) => { if (!stop.signal.aborted) { setFound(all.flat()); setBusy(false); } });
    return () => stop.abort();
  }, [typed]); // eslint-disable-line react-hooks/exhaustive-deps
  const w = q.trim().toLowerCase();
  const pages = menuFor(can).flatMap((g) => g.items).filter((i) => !w || i.text.toLowerCase().includes(w)).slice(0, w ? 4 : 8).map((i) => ({ kind: "Page", title: i.text, to: i.to }));
  const rows = [...found, ...pages];
  const go = (r) => { onClose(); nav(r.to); };
  const onKey = (e) => {
    if (e.key === "Escape") onClose();
    if (e.key === "Enter" && rows[at]) go(rows[at]);
    if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); const n = Math.max(0, Math.min(rows.length - 1, at + (e.key === "ArrowDown" ? 1 : -1))); setAt(n); list.current?.children[n]?.scrollIntoView({ block: "nearest" }); }
  };
  return (
    <div className="fixed inset-0 z-50 flex justify-center bg-slate-950/50 sm:p-4 sm:pt-[12vh]" role="dialog" aria-label="Find anything" onClick={onClose}>
      <div className="flex h-full w-full max-w-xl flex-col bg-white shadow-2xl sm:h-fit sm:max-h-[70vh] sm:rounded-md" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center gap-2 border-b border-slate-200 px-3"><Search size={18} className="text-slate-400" /><input autoFocus className="h-14 min-w-0 flex-1 bg-transparent text-base outline-none" placeholder="Name, mobile number, code or page" value={q} onChange={(e) => setQ(e.target.value)} onKeyDown={onKey} data-testid="quick-search" /><button type="button" className="p-2 text-slate-500" onClick={onClose} aria-label="Close"><X size={18} /></button></div>
        <ul ref={list} className="overflow-y-auto overscroll-contain py-1">
          {rows.map((r, i) => <li key={`${r.kind}${r.to}`}><button type="button" className={`flex w-full items-center gap-3 px-4 py-2.5 text-left ${i === at ? "bg-slate-100" : "hover:bg-slate-50"}`} onClick={() => go(r)} data-testid="quick-result"><span className="min-w-0 flex-1"><span className="block truncate text-sm font-medium text-slate-900">{r.title}</span>{r.sub && <span className="block truncate text-xs text-slate-500">{r.sub}</span>}</span><span className="shrink-0 text-xs text-slate-500">{r.kind}</span></button></li>)}
          {busy && <li className="px-4 py-3 text-sm text-slate-500">Looking…</li>}
          {!busy && !rows.length && <li className="px-4 py-6 text-center text-sm text-slate-500">Nothing found for “{q}”</li>}
        </ul>
      </div>
    </div>
  );
}
