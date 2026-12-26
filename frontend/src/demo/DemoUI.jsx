// What only the preview has: a button to sign in as anyone, and a window for papers and lists (the live site opens files).
import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Eye, X } from "lucide-react";
import { errMsg } from "../shared/api";
import { asset } from "../shared/links";
import { homeFor, useAuth } from "../shared/session";
import { Dialog } from "../shared/ui/dialog";
import { Waiting } from "../shared/view";
import { paper, person } from "./answers";

const PEOPLE = [
  ["Staff", [["admin", "Administrator", "Everything, with users and settings"], ["director", "Director", "All branches, company health, approvals"], ["branch.manager", "Branch manager", "Everything of the Erode branch"], ["sales.agent", "Sales agent", "Enquiries, visits, deals"],
    ["property.manager", "Property manager", "Leases, rent, repairs"], ["accountant", "Accountant", "Invoices, payouts, ledger"], ["shortstay.ops", "Short-stay team", "Bookings, calendar, cleaning"], ["marketing", "Marketing", "Website, articles, campaigns"], ["auditor", "Auditor", "Reads everything, changes nothing"]]],
  ["Customers", [["tenant", "Tenant", "Rent, EB and other bills, requests"], ["owner", "Owner or lessor", "Rent received, statements, bills, stays"], ["buyer", "Buyer", "The purchase step by step"], ["investor", "Investor", "Holdings, payouts, statements"]]],
];

function Switcher() {
  const [open, setOpen] = useState(false);
  const [fault, setFault] = useState("");
  const { user, login, logout } = useAuth();
  const nav = useNavigate();
  const as = async (key) => {
    setFault("");
    try { if (user) await logout(); const u = await login(`${key}@demo.sellandiamman.test`, "Demo@12345"); setOpen(false); nav(homeFor(u)); } catch (e) { setFault(errMsg(e)); }
  };
  return (
    <div className="demo-pill fixed bottom-[max(12px,env(safe-area-inset-bottom))] left-3 z-[45] lg:left-auto lg:right-4">
      {open && <div className="mb-2 w-[min(20rem,calc(100vw-24px))] border border-slate-300 bg-white p-4 shadow-xl" data-testid="demo-switcher">
        <div className="flex items-start justify-between gap-2"><p className="font-heading text-base font-semibold">Preview with sample data</p><button type="button" onClick={() => setOpen(false)} aria-label="Close" className="-m-2 p-2 text-slate-500"><X size={18} /></button></div>
        <p className="mt-1 text-xs text-slate-600">Look around as anyone. Nothing is saved here; on your live site everything works.</p>
        <div className="mt-3 max-h-[52vh] overflow-y-auto">{PEOPLE.map(([group, list]) => <div key={group} className="mb-3"><p className="mb-1 text-xs font-semibold text-slate-500">{group}</p>{list.map(([k, name, text]) => <button type="button" key={k} onClick={() => as(k)} className={`block w-full border-t border-slate-100 px-1 py-2 text-left hover:bg-slate-50 ${user && person() === k ? "bg-slate-100" : ""}`} data-testid={`demo-as-${k}`}><span className="block text-sm font-medium text-slate-900">{name}</span><span className="block text-xs text-slate-500">{text}</span></button>)}</div>)}</div>
        {fault && <p className="mt-2 text-xs text-red-700">{fault}</p>}
        <div className="mt-2 flex gap-4 border-t border-slate-200 pt-3 text-sm"><button type="button" className="underline" onClick={() => { setOpen(false); nav("/"); }}>Website</button>{user && <button type="button" className="underline" onClick={async () => { await logout(); setOpen(false); nav("/"); }}>Sign out</button>}</div>
      </div>}
      <button type="button" onClick={() => setOpen(!open)} className="flex items-center gap-2 rounded-full bg-slate-900 px-3.5 py-2 text-xs font-semibold text-white shadow-lg hover:bg-slate-700" aria-expanded={open} data-testid="demo-switcher-btn"><Eye size={14} />{user ? user.role_label || "Preview" : "Preview: sign in as…"}</button>
    </div>
  );
}

/** One line of a CSV file, with quoted values. */
const cells = (line) => (line.match(/("([^"]|"")*"|[^,]*)(,|$)/g) || []).slice(0, -1).map((c) => c.replace(/,$/, "").replace(/^"|"$/g, "").replace(/""/g, '"'));
function Paper({ d }) {
  if (d.pages) return <div className="space-y-3 bg-slate-100 p-2 sm:p-4">{d.pages.map((p, i) => <img key={p} src={asset(`/pdf/${p}`)} alt={`Page ${i + 1}`} className="mx-auto w-full max-w-3xl border border-slate-200 bg-white" />)}</div>;
  if (!d.text) return null;
  if (d.text.trimStart().startsWith("{")) return <pre className="max-h-[65vh] overflow-auto bg-slate-50 p-3 text-[11px] leading-4">{d.text}</pre>;
  const rows = d.text.replace(/^\uFEFF/, "").trim().split(/\r?\n/).map(cells);
  return <div className="max-h-[65vh] overflow-auto border border-slate-200"><table className="tbl w-full"><thead><tr>{rows[0].map((c, i) => <th key={`${c}${i}`}>{c}</th>)}</tr></thead><tbody>{rows.slice(1).map((r, i) => <tr key={i}>{r.map((c, k) => <td key={k} className="whitespace-nowrap">{c}</td>)}</tr>)}</tbody></table></div>;
}
function Viewer() {
  const [v, setV] = useState(null);
  useEffect(() => {
    const on = (e) => { setV(e.detail); paper(e.detail.path).then((d) => setV((x) => x && { ...x, d })); };
    window.addEventListener("preview-file", on);
    return () => window.removeEventListener("preview-file", on);
  }, []);
  return (
    <Dialog open={!!v} onClose={() => setV(null)} title={v?.name || "File"} note="The live site opens this as a file to keep, print or send." wide testid="demo-file-viewer">
      {v?.d ? <>{v.d.note && <p className="mb-3 bg-amber-50 p-3 text-sm text-amber-900">{v.d.note}</p>}<Paper d={v.d} /></> : <Waiting />}
    </Dialog>
  );
}

export default function DemoUI() { return <><Switcher /><Viewer /></>; }
