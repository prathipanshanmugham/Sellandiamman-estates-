import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { store } from "../../shared/base";
import { addDays, addMonths, fmtDate, fmtDay, fmtMonth, label, monthEnd, thisMonth, today } from "../../shared/format";
import { useFilters, useGet } from "../../shared/load";
import { ErrorBox, PageHeader } from "../../shared/view";

const TYPES = { visit: ["Site visits", "bg-blue-600"], stay: ["Short stays", "bg-emerald-600"], rent: ["Rent due", "bg-amber-500"], lease_end: ["Leases end", "bg-red-600"], task: ["Tasks", "bg-slate-500"], authorisation: ["Authorisations end", "bg-violet-600"] };
const WEEK = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const monday = (iso) => addDays(iso, -((new Date(`${iso}T00:00:00Z`).getUTCDay() + 6) % 7));

export default function Calendar() {
  const [f, set] = useFilters({ month: "", day: "" });
  const month = /^\d{4}-\d{2}$/.test(f.month) ? f.month : thisMonth();
  const [types, setTypes] = useState(() => store.get("se_cal_types", Object.keys(TYPES)));
  const first = monday(`${month}-01`);
  const days = useMemo(() => Array.from({ length: 42 }, (_, i) => addDays(first, i)), [first]);
  const g = useGet("/calendar", { frm: days[0], to: days[41] });
  // a day outside the month on the screen would show an empty panel that looks like a free day
  const day = f.day.startsWith(month) ? f.day : month === thisMonth() ? today() : `${month}-01`;
  const byDay = useMemo(() => {
    const out = {};
    (g.data || []).filter((e) => types.includes(e.type)).forEach((e) => {
      // a stay is on every day the guest is there, and on the day they leave
      const last = e.type === "stay" && e.end ? e.end : e.date;
      for (let d = e.date < days[0] ? days[0] : e.date; d <= last && d <= days[41]; d = addDays(d, 1)) (out[d] = out[d] || []).push({ ...e, leaving: e.type === "stay" && d === e.end, there: e.type === "stay" && d > e.date && d < e.end });
    });
    return out;
  }, [g.data, types, days]);
  const flip = (k) => { const next = types.includes(k) ? types.filter((x) => x !== k) : [...types, k]; setTypes(next); store.set("se_cal_types", next); };
  const go = (n) => set({ month: addMonths(month, n), day: "" });
  const agenda = days.filter((d) => d.startsWith(month) && (byDay[d] || []).some((e) => !e.there));
  return (
    <div data-testid="calendar-page">
      <PageHeader title="Calendar">
        <div className="flex items-center gap-1"><button type="button" className="btn-line btn-sm" onClick={() => go(-1)} aria-label="Previous month"><ChevronLeft size={15} /></button><span className="min-w-[7rem] text-center text-sm font-semibold" data-testid="calendar-month">{fmtMonth(month)}</span><button type="button" className="btn-line btn-sm" onClick={() => go(1)} aria-label="Next month"><ChevronRight size={15} /></button></div>
        {month !== thisMonth() && <button type="button" className="btn-line btn-sm" onClick={() => set({ month: "", day: "" })}>This month</button>}
      </PageHeader>
      <div className="chip-row mb-4 flex flex-wrap gap-2">{Object.entries(TYPES).map(([k, [l, c]]) => <button key={k} type="button" className={`chip ${types.includes(k) ? "" : "opacity-40"}`} aria-pressed={types.includes(k)} onClick={() => flip(k)}><i className={`inline-block h-2 w-2 rounded-full ${c}`} />{l}</button>)}</div>
      {g.error && <ErrorBox error={g.error} onRetry={g.reload} className="mb-4" />}
      <div className={`hidden md:block ${g.stale ? "opacity-50" : ""}`}>
        <div className="grid grid-cols-7 border-l border-t border-slate-200 bg-white">
          {WEEK.map((w) => <div key={w} className="border-b border-r border-slate-200 bg-slate-50 px-2 py-1.5 text-xs font-semibold text-slate-500">{w}</div>)}
          {days.map((k) => { const list = (byDay[k] || []).filter((e) => !e.there); return (
            <button key={k} type="button" onClick={() => set({ day: k, month: k.slice(0, 7) })} className={`min-h-[104px] border-b border-r border-slate-200 p-1.5 text-left align-top hover:bg-slate-50 ${k.startsWith(month) ? "" : "bg-slate-50/70 text-slate-400"} ${k === day ? "ring-2 ring-inset ring-slate-900" : ""}`} data-testid={`cal-day-${k}`}>
              <span className={`inline-flex h-6 w-6 items-center justify-center rounded-full text-xs ${k === today() ? "bg-slate-900 font-semibold text-white" : ""}`}>{Number(k.slice(8))}</span>
              <span className="mt-1 block space-y-0.5">{list.slice(0, 3).map((e, i) => <span key={i} className="flex items-center gap-1 truncate text-[11.5px] text-slate-700"><i className={`inline-block h-1.5 w-1.5 shrink-0 rounded-full ${TYPES[e.type][1]}`} />{e.time ? `${e.time} ` : ""}{e.leaving ? "Leaves: " : ""}{e.title.split(" · ")[1] || e.title}</span>)}{list.length > 3 && <span className="text-[11.5px] text-slate-500">+{list.length - 3} more</span>}</span>
            </button>); })}
        </div>
        <DayList date={day} list={byDay[day] || []} />
      </div>
      <div className="space-y-4 md:hidden" data-testid="calendar-agenda">
        {agenda.length === 0 && <p className="panel p-6 text-center text-sm text-slate-500">{g.loading ? "Loading…" : `Nothing in ${fmtMonth(month)}.`}</p>}
        {agenda.map((k) => <DayList key={k} date={k} list={byDay[k].filter((e) => !e.there)} />)}
        {month === thisMonth() && today() < monthEnd(month) && agenda.length > 0 && <button type="button" className="btn-line w-full" onClick={() => go(1)}>Next month</button>}
      </div>
    </div>
  );
}

function DayList({ date, list }) {
  return (
    <div className="panel mt-4 md:mt-6">
      <p className="border-b border-slate-100 px-4 py-2.5 text-sm font-semibold">{fmtDay(date)}{date === today() ? " · Today" : ""}</p>
      {list.length === 0 ? <p className="px-4 py-4 text-sm text-slate-500">Nothing on this day.</p>
        : <ul className="divide-y divide-slate-100">{list.map((e, i) => <li key={i}><Link to={e.link} className="flex items-start gap-3 px-4 py-3 hover:bg-slate-50"><i className={`mt-1.5 inline-block h-2 w-2 shrink-0 rounded-full ${TYPES[e.type][1]}`} /><span className="min-w-0 flex-1"><span className="block text-sm font-medium text-slate-900">{e.time ? `${e.time} · ` : ""}{e.title}{e.leaving ? " leaves" : e.there ? " (staying)" : ""}</span><span className="block text-xs text-slate-500">{e.sub}{e.end && !e.leaving ? ` · until ${fmtDate(e.end)}` : ""}</span></span><span className="shrink-0 text-xs text-slate-500">{label(e.status)}</span></Link></li>)}</ul>}
    </div>
  );
}
