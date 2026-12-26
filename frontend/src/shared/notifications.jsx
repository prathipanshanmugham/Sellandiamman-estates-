// The bell. Only the number of unread messages is asked for, and only while the page is in view.
import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Bell } from "lucide-react";
import { get, post } from "./api";
import { fmtWhen } from "./format";
import { Popover } from "./ui/popover";

const inside = (link) => /^\/(?!\/)/.test(link || ""); // never an address outside the app

export function Notifications({ unread, onRead }) {
  const nav = useNavigate();
  const [n, setN] = useState(0);
  const [open, setOpen] = useState(false);
  const [items, setItems] = useState(null);
  const count = useCallback(() => { if (unread == null && document.visibilityState === "visible") get("/notifications/unread").then((d) => setN(d.unread), () => {}); }, [unread]);
  useEffect(() => {
    count();
    const t = setInterval(count, 60e3);
    document.addEventListener("visibilitychange", count);
    return () => { clearInterval(t); document.removeEventListener("visibilitychange", count); };
  }, [count]);
  const number = unread ?? n;
  const show = (o) => { setOpen(o); if (o) { setItems(null); get("/notifications", { limit: 30 }).then((d) => setItems(d.items), () => setItems([])); } };
  const changed = (left) => { setN(left); onRead?.(); };
  const go = (x) => {
    setOpen(false);
    if (!x.read) post(`/notifications/${x.id}/read`).then(() => changed(Math.max(0, number - 1)), () => {});
    if (inside(x.link)) nav(x.link);
  };
  return (
    <Popover open={open} onOpenChange={show} className="flex max-h-[70dvh] w-[min(22rem,calc(100vw-1rem))] flex-col p-0"
      trigger={<button type="button" className="relative p-2 text-slate-600 hover:text-slate-900" aria-label={number ? `Notifications, ${number} unread` : "Notifications"} data-testid="notifications-btn"><Bell size={19} />{number > 0 && <span className="absolute right-0.5 top-0.5 min-w-4 rounded-full bg-brand-red px-1 text-center text-[10px] font-semibold leading-4 text-white" data-testid="notifications-count">{number > 99 ? "99+" : number}</span>}</button>}>
      <div className="flex items-center justify-between border-b border-slate-200 px-3 py-2.5"><p className="font-heading text-sm font-semibold">Notifications</p>{number > 0 && <button type="button" className="tap text-xs font-medium text-slate-600 hover:underline" onClick={() => post("/notifications/read").then(() => { setItems((l) => (l || []).map((x) => ({ ...x, read: true }))); changed(0); }, () => {})}>Mark all as read</button>}</div>
      <ul className="overflow-y-auto overscroll-contain">
        {(items || []).map((x) => <li key={x.id}><button type="button" className={`block w-full border-b border-slate-100 px-3 py-2.5 text-left hover:bg-slate-50 ${x.read ? "" : "bg-blue-50/50"}`} onClick={() => go(x)}><span className="block text-sm font-medium text-slate-900">{x.title}</span>{x.body && <span className="mt-0.5 block break-words text-xs text-slate-600">{x.body}</span>}<span className="mt-1 block text-[11px] text-slate-500">{fmtWhen(x.created_at)}</span></button></li>)}
        {items && !items.length && <li className="px-3 py-8 text-center text-sm text-slate-500">Nothing yet.</li>}
        {!items && <li className="px-3 py-8 text-center text-sm text-slate-500">Loading…</li>}
      </ul>
    </Popover>
  );
}
