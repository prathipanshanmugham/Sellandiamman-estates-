// Every home on one page, four weeks at a time. A bar starts on the afternoon of arrival and ends on the morning of leaving.
import { useEffect, useMemo, useRef, useState } from "react";
import { AlertTriangle, ChevronLeft, ChevronRight } from "lucide-react";
import { del } from "../../shared/api";
import { act, useDialog } from "../../shared/dialogs";
import { addDays, daysBetween, fmtDate, fmtMonth, today } from "../../shared/format";
import { useGet, useMedia } from "../../shared/load";
import { Load } from "../../shared/view";
import { CLOSED } from "./Booking";
import { COLOUR, Platform } from "./parts";

const WEEKDAY = ["Su", "Mo", "Tu", "We", "Th", "Fr", "Sa"];
const known = (name) => (name?.startsWith("Guest via") ? "Guest" : name);

export default function StayCalendar({ stamp, w, onBooking, onNew, onChange }) {
  const [start, setStart] = useState(() => addDays(today(), -3));
  const phone = useMedia("(max-width: 639px)");
  const { confirm } = useDialog();
  const DAYS = 28;
  const CELL = phone ? 38 : 34;
  const end = addDays(start, DAYS);
  const g = useGet("/short-stay/calendar", { frm: start, to: end, at: stamp });
  const days = useMemo(() => Array.from({ length: DAYS }, (_, i) => addDays(start, i)), [start]);
  const now = today();
  const at = (d) => Math.max(0, Math.min(DAYS, daysBetween(start, d)));
  const box = useRef(null);
  useEffect(() => { if (box.current) box.current.scrollLeft = 0; }, [start]);
  const reopen = async (k, home) => {
    if (k.channel_id) { await confirm({ title: `${home}: closed on the platform`, body: "These nights were closed there. Open them on the platform, then press “Look now” under Homes and prices.", okLabel: "All right", cancelLabel: "Close" }); return; }
    if (await confirm({ title: `Open ${home} again?`, body: `${fmtDate(k.start)} to ${fmtDate(k.end)}, closed for: ${k.note || CLOSED.find((c) => c.value === k.reason)?.label || k.reason}.`, okLabel: "Open the nights" })) act(async () => { await del(`/short-stay/blocks/${k.id}`); await g.reload(); onChange(); }, "Open again");
  };
  return (
    <div data-testid="stay-calendar">
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <button type="button" className="btn-line btn-sm" onClick={() => setStart(addDays(start, -14))} aria-label="Two weeks earlier"><ChevronLeft size={15} /></button><button type="button" className="btn-line btn-sm" onClick={() => setStart(addDays(now, -3))}>Today</button><button type="button" className="btn-line btn-sm" onClick={() => setStart(addDays(start, 14))} aria-label="Two weeks later"><ChevronRight size={15} /></button>
        <input type="date" className="inp !w-auto !py-1.5" value={start} onChange={(e) => e.target.value && setStart(e.target.value)} aria-label="Starts on" />
        <span className="text-sm text-slate-600">{fmtMonth(start)}{end.slice(0, 7) !== start.slice(0, 7) && ` to ${fmtMonth(end)}`}</span>
      </div>
      <Load of={g}>{(d) => (!d.units.length ? <p className="panel p-8 text-center text-sm text-slate-500">No homes for short stays yet. Add a property that is “Short stay”.</p> : (
        <div ref={box} className={`panel overflow-x-auto overscroll-x-contain ${g.stale ? "opacity-50" : ""}`}>
          <div className="min-w-max" style={{ display: "grid", gridTemplateColumns: `${phone ? 116 : 190}px repeat(${DAYS}, ${CELL}px)` }}>
            <div className="sticky left-0 z-10 border-b border-r border-slate-200 bg-slate-50 px-3 py-2 text-xs font-semibold text-slate-600">Home</div>
            {days.map((x) => { const wd = new Date(`${x}T00:00:00Z`).getUTCDay(); return <div key={x} className={`border-b border-l border-slate-200 py-1 text-center text-[11px] leading-tight ${x === now ? "bg-slate-900 text-white" : wd === 0 || wd === 6 ? "bg-slate-200 text-slate-700" : "bg-slate-50 text-slate-600"}`}>{WEEKDAY[wd]}<br /><b>{Number(x.slice(8))}</b></div>; })}
            {d.units.map((u) => [
              <div key={`${u.id}n`} className="sticky left-0 z-10 flex min-w-0 flex-col justify-center border-b border-r border-slate-200 bg-white px-3 py-1.5 text-xs"><p className="line-clamp-2 font-medium leading-tight text-slate-900" title={u.title}>{u.title}</p><p className="truncate text-slate-500">{u.locality}</p></div>,
              <div key={`${u.id}r`} className="relative border-b border-slate-100" style={{ gridColumn: `2 / span ${DAYS}`, display: "grid", gridTemplateColumns: `repeat(${DAYS}, ${CELL}px)` }}>
                {days.map((x) => <button key={x} type="button" disabled={!w} className={`h-12 border-l border-slate-100 ${w ? "hover:bg-slate-100" : ""} ${x === now ? "bg-slate-50" : ""}`} onClick={() => onNew({ property_id: u.id, home: u.title, check_in: x, check_out: addDays(x, 1) })} aria-label={`New booking, ${u.title}, ${fmtDate(x)}`} />)}
                {d.blocks.filter((k) => k.property_id === u.id).map((k) => { const s = at(k.start); const e = at(k.end); return e > s && <button key={k.id} type="button" disabled={!w} onClick={() => reopen(k, u.title)} className="stay-block absolute top-1.5 flex h-9 items-center overflow-hidden rounded-sm px-1.5 text-left text-[11px] text-slate-700" style={{ left: s * CELL + 2, width: (e - s) * CELL - 4 }} title={`Closed ${fmtDate(k.start)} to ${fmtDate(k.end)}`}><span className="truncate">{k.note || CLOSED.find((c) => c.value === k.reason)?.label || "Closed"}</span></button>; })}
                {d.bookings.filter((b) => b.property_id === u.id).map((b) => {
                  const s = daysBetween(start, b.check_in); const e = daysBetween(start, b.check_out);
                  const from = Math.max(0, s * CELL + CELL / 2); const to = Math.min(DAYS * CELL, e * CELL + CELL / 2 - 4);
                  const ask = ["conflict", "requested"].includes(b.status);
                  return to > from && <button key={b.id} type="button" onClick={() => onBooking(b.id)} className={`absolute top-1.5 flex h-9 items-center gap-1 overflow-hidden rounded-sm px-1.5 text-left text-[11px] font-medium text-white ${ask ? "ring-2 ring-amber-400" : ""} ${b.status === "requested" ? "opacity-70" : b.status === "completed" ? "opacity-60" : ""}`} style={{ left: from, width: Math.max(16, to - from), background: COLOUR[b.platform] || COLOUR.other }} title={`${known(b.guest_name)}, ${fmtDate(b.check_in)} to ${fmtDate(b.check_out)}`} data-testid={`cal-booking-${b.code}`}>{(b.needs_details || ask) && <AlertTriangle size={11} className="shrink-0" />}<span className="truncate">{known(b.guest_name)}</span></button>; })}
              </div>])}
          </div>
        </div>))}</Load>
      <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-slate-600">{["direct", "website", "airbnb", "booking_com", "makemytrip", "agoda"].map((k) => <Platform key={k} platform={k} name={k === "direct" ? "Direct" : k === "website" ? "Our website" : undefined} />)}<span className="flex items-center gap-1.5"><span className="stay-block inline-block h-2.5 w-2.5" />Closed</span><span className="flex items-center gap-1.5"><AlertTriangle size={12} />Needs something from you</span></div>
      {w && <p className="mt-1 text-xs text-slate-500">Touch a free night to book it, or a bar to open the booking.</p>}
    </div>
  );
}
