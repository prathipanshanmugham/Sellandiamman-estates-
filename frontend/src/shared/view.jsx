// The building blocks of every page: headings, tables, chips, figures, and the four states of anything that loads.
import { Children, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { ChevronLeft, ChevronRight, MoreHorizontal, RotateCw, Search, SlidersHorizontal, X } from "lucide-react";
import { errMsg } from "./api";
import { isDay, label, num } from "./format";
import { useDebounced } from "./load";
import { Dialog } from "./ui/dialog";
import { Popover, PopoverClose } from "./ui/popover";

// ---------- Loading, failed, not found, empty ----------
export function Waiting({ text = "Loading…", full = false }) {
  return <div className={`flex items-center justify-center p-8 text-sm text-slate-500 ${full ? "min-h-screen" : "min-h-[30vh]"}`} role="status" data-testid="loading">{text}</div>;
}
export function ErrorBox({ error, onRetry, className = "" }) {
  return (
    <div className={`panel flex flex-wrap items-center justify-between gap-3 border-red-200 bg-red-50 p-4 text-sm text-red-900 ${className}`} role="alert" data-testid="load-error">
      <p className="min-w-0 flex-1">{errMsg(error)}</p>{onRetry && <button type="button" className="btn-line btn-sm" onClick={() => onRetry()} data-testid="retry-btn"><RotateCw size={14} /> Try again</button>}
    </div>
  );
}
export function Missing({ what = "This record", back, backLabel = "Back to the list" }) {
  return <div className="py-14 text-center" data-testid="not-found"><h2 className="font-heading text-xl font-semibold">{what} was not found</h2><p className="mt-2 text-sm text-slate-500">It may have been removed, or it belongs to another branch.</p>{back && <Link className="btn-line mt-5" to={back}>{backLabel}</Link>}</div>;
}
/** The states of one loaded thing. `of` is what useGet returns; children get the data once it is there. */
export function Load({ of: g, children, what, back, compact = false }) {
  if (g.data === undefined) {
    if (g.error?.status === 404) return <Missing what={what} back={back} />;
    if (g.error) return <ErrorBox error={g.error} onRetry={g.reload} />;
    return compact ? <p className="py-6 text-center text-sm text-slate-400" role="status">Loading…</p> : <Waiting />;
  }
  return <>{g.error && <ErrorBox error={g.error} onRetry={g.reload} className="mb-4" />}{children(g.data)}</>;
}

// ---------- Headings ----------
export function PageHeader({ title, sub, back, children }) {
  return (
    <div className="mb-4 border-b border-slate-200 pb-4 sm:mb-6 sm:flex sm:flex-wrap sm:items-end sm:justify-between sm:gap-3 sm:pb-5">
      <div className="min-w-0">
        {back && <Link to={back[0]} className="tap mb-1 inline-flex items-center gap-1 text-xs font-medium text-slate-500 hover:text-slate-900"><ChevronLeft size={14} />{back[1]}</Link>}
        <h1 className="break-words font-heading text-xl font-semibold text-slate-900 sm:text-2xl" data-testid="page-title">{title}</h1>
        {sub && <div className="mt-1 text-[13px] leading-snug text-slate-500 sm:text-sm">{sub}</div>}
      </div>
      <div className="acts mt-3 flex flex-wrap items-center gap-2 empty:hidden sm:mt-0 [&>.btn-dark]:max-sm:order-first">{children}</div>
    </div>
  );
}
export function Section({ title, note, children, actions, testid, className = "", id }) {
  return (
    <section id={id} className={`panel min-w-0 scroll-mt-20 p-4 sm:p-5 ${className}`} data-testid={testid}>
      {(title || actions) && <div className="mb-3 flex flex-wrap items-start justify-between gap-2"><div className="min-w-0"><h2 className="font-heading text-base font-semibold text-slate-900">{title}</h2>{note && <p className="mt-0.5 text-xs text-slate-500">{note}</p>}</div>{actions && <div className="flex flex-wrap gap-2">{actions}</div>}</div>}
      {children}
    </section>
  );
}

// ---------- Status chips ----------
const TONES = { green: "bg-emerald-50 text-emerald-800 border-emerald-200", amber: "bg-amber-50 text-amber-800 border-amber-200", blue: "bg-blue-50 text-blue-800 border-blue-200", red: "bg-red-50 text-red-800 border-red-200", grey: "bg-slate-50 text-slate-600 border-slate-200" };
const TONE_OF = {
  green: "published verified won paid active completed done approved settled final operating healthy resolved signed live",
  amber: "verification_pending pending partially_paid partly_paid due requested high pending_manual_transfer authorisation needs_details rent exiting attention on_hold invited ending in_next_statement requirements",
  blue: "negotiation agreement issued confirmed in_progress checked_in scheduled ready_to_market under_offer open visit funded acknowledged assigned closing contacted qualified matched site_visit in_statement",
  red: "lost cancelled rejected disputed void urgent overdue failed no_show lease_end conflict critical late expired",
};
const STATUS_TONE = Object.fromEntries(Object.entries(TONE_OF).flatMap(([t, words]) => words.split(" ").map((w) => [w, t])));
export const toneOf = (v) => STATUS_TONE[v] || "grey";
export function Badge({ v, tone, text, testid }) {
  return <span className={`inline-block whitespace-nowrap rounded-sm border px-2 py-0.5 text-[11.5px] font-semibold ${TONES[tone || toneOf(v)]}`} data-testid={testid}>{text || label(v)}</span>;
}

// ---------- Figures ----------
export function Kpi({ title, value, hint, testid, to, tone }) {
  const cls = `panel block min-w-0 p-3 text-left sm:p-4 ${to ? "hover:border-slate-400" : ""}`;
  const body = <>
    <p className="text-xs font-medium leading-tight text-slate-500">{title}</p>
    <p className={`mt-1.5 break-words font-heading text-xl font-semibold tabular sm:text-2xl ${tone === "red" ? "text-red-700" : "text-slate-900"}`}>{value}</p>
    {hint && <p className="mt-1 text-xs leading-snug text-slate-500">{hint}</p>}
  </>;
  return to ? <Link to={to} className={cls} data-testid={testid}>{body}</Link> : <div className={cls} data-testid={testid}>{body}</div>;
}
export const Kpis = ({ children, cols = "grid-cols-2 lg:grid-cols-4" }) => <div className={`mb-4 grid gap-2 sm:mb-6 sm:gap-3 ${cols}`}>{children}</div>;
export function Facts({ items, cols = "grid-cols-2 sm:grid-cols-3" }) {
  return <dl className={`facts grid gap-x-6 gap-y-3 ${cols}`}>{items.filter((x) => x && x[1] !== undefined).map(([k, v]) => <div key={k} className="min-w-0"><dt className="text-xs text-slate-500">{k}</dt><dd className="mt-0.5 break-words text-sm text-slate-800">{v === null || v === "" ? "-" : v}</dd></div>)}</dl>;
}

// ---------- Tables ----------
// On phones each row is a card. A column may set `m`: "top" (reference line), "badge" (status chip, top right),
// "title" (headline), "wide" (full width) or "hide" (left out on phones); others sit two to a row.
export function DataTable({ columns, rows, list, onRow, to, empty = "Nothing here yet.", testid = "data-table", loading, footer }) {
  const data = rows || list?.rows || [];
  const cols = columns.filter(Boolean);
  const busy = loading ?? list?.loading;
  const first = !data.length;
  const open = to || onRow;
  if (list?.error && first) return <ErrorBox error={list.error} onRetry={list.reload} />;
  return (
    <>
      {list?.error && <ErrorBox error={list.error} onRetry={list.reload} className="mb-2" />}
      <div className={`panel overflow-x-auto transition-opacity ${list?.stale ? "opacity-50" : ""}`} data-testid={testid} aria-busy={busy || undefined}>
        <table className="tbl tbl-cards w-full">
          <thead><tr>{cols.map((c) => <th key={c.key} className={c.right ? "!text-right" : ""}>{c.label}</th>)}</tr></thead>
          <tbody>
            {data.map((r, i) => <Row key={r.id || i} r={r} i={i} cols={cols} to={to?.(r)} onRow={onRow} open={open} testid={testid} />)}
            {first && <tr><td colSpan={cols.length} className="empty-cell py-10 text-center text-slate-500">{busy ? "Loading…" : empty}</td></tr>}
          </tbody>
          {footer && !first && <tfoot>{footer}</tfoot>}
        </table>
      </div>
      {list && <Pager list={list} />}
    </>
  );
}
function Row({ r, i, cols, to, onRow, open, testid }) {
  const link = useRef(null);
  const go = () => (to ? link.current?.click() : onRow?.(r));
  const head = cols.findIndex((c) => c.m === "title");
  return (
    <tr onClick={open ? (e) => { if (!e.target.closest("a,button,input,select,label")) go(); } : undefined} onKeyDown={onRow ? (e) => { if (e.key === "Enter" && e.target === e.currentTarget) go(); } : undefined}
      tabIndex={onRow && !to ? 0 : undefined} className={open ? "cursor-pointer hover:bg-slate-50 focus:bg-slate-50" : ""} data-testid={`${testid}-row-${i}`}>
      {cols.map((c, n) => {
        const body = c.render ? c.render(r) : r[c.key] ?? "-";
        return <td key={c.key} data-label={typeof c.label === "string" ? c.label : ""} data-m={c.m} className={c.right ? "lg:text-right lg:tabular" : ""}>{to && n === (head < 0 ? 0 : head) ? <Link ref={link} to={to} className="block text-inherit hover:underline">{body}</Link> : body}</td>;
      })}
    </tr>
  );
}
export function Pager({ list }) {
  const { page, pages, total, setPage } = list;
  if (!setPage || pages < 2) return total > 20 ? <p className="mt-2 text-xs text-slate-500">{num(total)} in all</p> : null;
  return (
    <nav className="mt-3 flex items-center justify-between gap-2 text-sm text-slate-600" aria-label="Pages">
      <button type="button" className="btn-line btn-sm" disabled={page <= 1} onClick={() => { setPage(page - 1); window.scrollTo({ top: 0 }); }}><ChevronLeft size={15} /> Back</button>
      <span className="text-center text-xs">Page {num(page)} of {num(pages)} · {num(total)} in all</span>
      <button type="button" className="btn-line btn-sm" disabled={page >= pages} onClick={() => { setPage(page + 1); window.scrollTo({ top: 0 }); }} data-testid="next-page">Next <ChevronRight size={15} /></button>
    </nav>
  );
}

// ---------- Finding and choosing ----------
/** Tells its page what was typed, a moment after the typing stops. */
export function SearchBox({ value, onChange, placeholder = "Search", testid = "search-input", className = "" }) {
  const [text, setText] = useState(value || "");
  const settled = useDebounced(text, 350);
  const sent = useRef(value || "");
  useEffect(() => { if (settled !== sent.current) { sent.current = settled; onChange(settled); } }, [settled]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if ((value || "") !== sent.current) { sent.current = value || ""; setText(value || ""); } }, [value]);
  return (
    <div className={`fb-full relative min-w-0 sm:w-64 ${className}`}>
      <Search size={15} className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-slate-400" />
      <input type="search" className="inp !pl-8 !pr-8 [&::-webkit-search-cancel-button]:hidden" value={text} onChange={(e) => setText(e.target.value)} placeholder={placeholder} aria-label={placeholder} data-testid={testid} />
      {text && <button type="button" className="absolute right-1 top-1/2 -translate-y-1/2 p-1.5 text-slate-400 hover:text-slate-700" onClick={() => setText("")} aria-label="Clear search"><X size={14} /></button>}
    </div>
  );
}
// The chosen one of a row that scrolls sideways is brought into view.
function useInView(value) {
  const row = useRef(null);
  useEffect(() => {
    const on = row.current?.querySelector('[aria-selected="true"]');
    if (on) row.current.scrollLeft = on.offsetLeft - (row.current.clientWidth - on.offsetWidth) / 2;
  }, [value]);
  return row;
}
/** One of a few: [["", "All", 12], ["open", "Open", 4]]. The number is left out when it is not known. */
export function Chips({ value, onChange, items, testid, className = "" }) {
  const row = useInView(value);
  return (
    <div ref={row} className={`chip-row relative mb-3 flex flex-wrap gap-1.5 ${className}`} role="tablist" data-testid={testid}>
      {items.filter(Boolean).map(([v, text, n]) => <button key={v} type="button" role="tab" aria-selected={value === v} className={`chip ${value === v ? "chip-on" : ""}`} onClick={() => onChange(v)} data-testid={testid && `${testid}-${v || "all"}`}>{text}{n != null && <span className={`tabular ${value === v ? "text-slate-300" : "text-slate-500"}`}>{num(n)}</span>}</button>)}
    </div>
  );
}
/** Tabs of a page, with a line under the open one. */
export function Tabs({ value, onChange, items, testid = "tabs" }) {
  const row = useInView(value);
  return (
    <div ref={row} className="chip-row relative mb-4 flex gap-1 overflow-y-hidden border-b border-slate-200" role="tablist" data-testid={testid}>
      {items.filter(Boolean).map(([v, text, n]) => <button key={v} type="button" role="tab" aria-selected={value === v} className={`-mb-px min-h-10 whitespace-nowrap border-b-2 px-3 py-2 text-sm font-medium ${value === v ? "border-slate-900 text-slate-900" : "border-transparent text-slate-500 hover:text-slate-900"}`} onClick={() => onChange(v)} data-testid={`${testid}-${v}`}>{text}{n ? <span className="ml-1.5 rounded-full bg-slate-100 px-1.5 text-xs text-slate-700">{num(n)}</span> : null}</button>)}
    </div>
  );
}
export function Pick({ value, onChange, options, all, name, className = "", testid }) {
  return <select className={`inp sm:!w-auto ${className}`} value={value ?? ""} onChange={(e) => onChange(e.target.value)} aria-label={name || all} data-testid={testid}>{all && <option value="">{all}</option>}{options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</select>;
}
const chosen = (el) => { const x = el.props || {}; return !!(x.value || x.frm || x.to || (el.type === "label" && Children.toArray(x.children).some((c) => c.props?.checked))); };
/** The search box and the choices beside it. On a phone the choices sit behind one button, which says how many are in use. */
export function Filters({ children }) {
  const [open, setOpen] = useState(false);
  const [first, ...rest] = Children.toArray(children);
  const used = rest.filter(chosen).length;
  if (!rest.length) return <div className="mb-3">{first}</div>;
  return (
    <div className="mb-3 sm:flex sm:flex-wrap sm:items-center sm:gap-2">
      <div className="flex gap-2 sm:contents"><div className="min-w-0 flex-1 sm:flex-none">{first}</div>
        <button type="button" className={`btn-line shrink-0 !px-3 sm:!hidden ${used ? "!border-slate-900" : ""}`} onClick={() => setOpen(!open)} aria-expanded={open} data-testid="filters-btn"><SlidersHorizontal size={16} />{used ? `Filters (${used})` : "Filters"}</button></div>
      <div className={`${open ? "filter-bar mt-2 grid" : "hidden"} sm:contents`}>{rest}</div>
    </div>
  );
}
/** From and to. A date is used once it is complete, not at every key. */
export function DateRange({ frm, to, onChange, testids = ["from", "to"] }) {
  const [v, setV] = useState({ frm: frm || "", to: to || "" });
  useEffect(() => setV({ frm: frm || "", to: to || "" }), [frm, to]);
  const set = (k, x) => { const next = { ...v, [k]: x }; setV(next); if ((!x || isDay(x)) && !(next.frm && next.to && next.frm > next.to)) onChange(next); };
  const cls = "inp w-full min-w-0 !px-2 !py-1.5 sm:!w-[9.75rem]";
  return (
    <div className="fb-full grid w-full grid-cols-2 gap-2 text-xs text-slate-500 sm:flex sm:w-auto sm:items-center sm:gap-1.5">
      <label className="min-w-0"><span className="mb-1 block sm:hidden">From</span><input type="date" className={cls} value={v.frm} max={v.to || undefined} onChange={(e) => set("frm", e.target.value)} aria-label="From date" data-testid={testids[0]} /></label>
      <span className="hidden sm:inline" aria-hidden="true">to</span>
      <label className="min-w-0"><span className="mb-1 block sm:hidden">To</span><input type="date" className={cls} value={v.to} min={v.frm || undefined} onChange={(e) => set("to", e.target.value)} aria-label="To date" data-testid={testids[1]} /></label>
    </div>
  );
}

// ---------- Actions ----------
/** The less common actions of a record, behind one button. items: [text, onClick, {danger, to}] */
export function More({ items, name = "More", small = !name, testid = "more-btn" }) {
  const list = items.filter(Boolean);
  if (!list.length) return null;
  const cls = "block w-full rounded-sm px-3 py-2.5 text-left text-sm hover:bg-slate-100";
  return (
    <Popover className="w-60 p-1.5" trigger={<button type="button" className={`btn-line ${small ? "btn-sm" : ""}`} aria-label={name || "More"} data-testid={testid}><MoreHorizontal size={16} />{name}</button>}>
      {list.map(([text, fn, o = {}]) => <PopoverClose asChild key={text}>{o.to ? <Link to={o.to} className={cls}>{text}</Link> : <button type="button" className={`${cls} ${o.danger ? "text-red-700" : ""}`} onClick={fn} data-testid={o.testid}>{text}</button>}</PopoverClose>)}
    </Popover>
  );
}
/** A button that waits for what it started, so a second press does nothing. */
export function Do({ onClick, children, className = "btn-line", busyText, ...rest }) {
  const [busy, setBusy] = useState(false);
  const alive = useRef(true);
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  const run = async (e) => { e.stopPropagation(); if (busy) return; setBusy(true); try { await onClick(e); } finally { if (alive.current) setBusy(false); } };
  return <button type="button" className={className} {...rest} disabled={busy || rest.disabled} onClick={run}>{busy && busyText ? busyText : children}</button>;
}
export const Modal = Dialog;

// ---------- Small lists ----------
export function History({ items, empty = "Nothing yet." }) {
  if (!items?.length) return <p className="text-sm text-slate-500">{empty}</p>;
  return <ol className="space-y-3">{items.map((x, i) => <li key={x.id || i} className="border-l-2 border-slate-200 pl-3 text-sm"><p className="break-words text-slate-800">{x.text}</p><p className="mt-0.5 text-xs text-slate-500">{x.meta}</p></li>)}</ol>;
}
/** A line of a list inside a section: title, a note under it, and something on the right. */
export function Line({ to, onClick, title, sub, right, testid }) {
  const body = <><div className="min-w-0 flex-1"><p className="break-words text-sm font-medium text-slate-900">{title}</p>{sub && <p className="mt-0.5 break-words text-xs text-slate-500">{sub}</p>}</div>{right && <div className="shrink-0 text-right text-sm text-slate-700">{right}</div>}</>;
  const cls = "flex w-full items-start gap-3 border-b border-slate-100 py-2.5 text-left last:border-0";
  if (to) return <Link to={to} className={`${cls} hover:bg-slate-50`} data-testid={testid}>{body}</Link>;
  return onClick ? <button type="button" onClick={onClick} className={`${cls} hover:bg-slate-50`} data-testid={testid}>{body}</button> : <div className={cls} data-testid={testid}>{body}</div>;
}
