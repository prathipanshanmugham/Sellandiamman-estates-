import { lazy, Suspense, useEffect, useState } from "react";
import { patch, post } from "../../shared/api";
import { act } from "../../shared/dialogs";
import { FormDialog } from "../../shared/form";
import { addDays, fmtDate, fmtDay, inr, options, plural, today } from "../../shared/format";
import { useFilters, useListPage, usePaged, useShared } from "../../shared/load";
import { useAuth } from "../../shared/session";
import { Chips, DataTable, Do, Filters, Line, PageHeader, Pick, SearchBox, Section, Tabs, Waiting } from "../../shared/view";
import { useCounts } from "../Layout";
import { Booking, CLOSED, NewBooking } from "./Booking";
import StayCalendar from "./Calendar";
import Homes from "./Homes";
import { Platform, StayBadge } from "./parts";

const Performance = lazy(() => import("./Performance")); // the only part that needs the chart library
const known = (b) => (b.guest_name?.startsWith("Guest via") ? "Guest, name missing" : b.guest_name);
// links from the to-do page say what to show
const SHOW = { stay_requests: "requested", stay_conflicts: "conflict", arrivals: "arriving", no_check_in: "arriving", departures: "leaving", stay_details: "needs_details", stays_to_settle: "to_settle" };

function Group({ title, note, status, stamp, onOpen, button }) {
  const list = usePaged("/bookings", { status, limit: 20, at: stamp });
  if (!list.rows.length) return null;
  return <Section title={`${title} (${list.total})`} note={note} testid={`stays-${status}`}>{list.rows.map((b) => <div key={b.id} className="flex items-center gap-2 border-b border-slate-100 last:border-0"><div className="min-w-0 flex-1 [&>*]:border-0"><Line onClick={() => onOpen(b.id)} title={known(b)} sub={`${b.property_title} · ${fmtDay(b.check_in)} to ${fmtDay(b.check_out)} · ${plural(b.guests, "guest")}`} /></div>{button?.(b)}</div>)}</Section>;
}

function Today({ stamp, onOpen, onChange, w }) {
  const { counts } = useCounts();
  const move = (b, status, said) => act(async () => { await patch(`/bookings/${b.id}/status`, { status }); onChange(); }, said);
  const g = { stamp, onOpen };
  const quiet = ["stay_requests", "stay_conflicts", "arrivals", "departures", "no_check_in", "stay_details", "stays_to_settle"].every((k) => !counts[k]);
  return (
    <div className="grid items-start gap-4 lg:grid-cols-2" data-testid="stays-today">
      <Group {...g} status="conflict" title="Sold twice" note="Solve these first: two guests, one home." />
      <Group {...g} status="requested" title="Asked for on the website" note="The nights are not held until you confirm." />
      <Group {...g} status="arriving" title="Arriving" button={(b) => w && b.check_in <= today() && <Do className="btn-dark btn-sm" onClick={() => move(b, "checked_in", "Checked in")}>Check in</Do>} />
      <Group {...g} status="leaving" title="Leaving" button={(b) => w && <Do className="btn-dark btn-sm" onClick={() => move(b, "completed", "They left")}>Check out</Do>} />
      <Group {...g} status="staying" title="Staying now" />
      <Group {...g} status="needs_details" title="Without the guest's details" note="Copy the name, mobile and amounts from the platform." />
      <Group {...g} status="to_settle" title="To settle with the owner" note="The stay is over. Check the amounts, then settle." />
      <Group {...g} status="upcoming" title="Coming up" />
      {quiet && <p className="text-sm text-slate-500 lg:col-span-2">Nothing else needs you today.</p>}
    </div>
  );
}

function Bookings({ onOpen, stamp }) {
  const platforms = useShared("/short-stay/platforms", []);
  const { f, set, list } = useListPage("/bookings", { tab: "", booking: "", show: "", status: "upcoming", platform: "", property_id: "", q: "" }, { ui: ["tab", "booking", "show"], fixed: { at: stamp }, every: { status: "all" } });
  const n = list.extra.counts || {};
  return (
    <div>
      <Chips value={f.status} onChange={(status) => set({ status, show: "" })} testid="booking-status" items={[["upcoming", "Coming up", n.upcoming], ["staying", "Staying", n.staying], ["requested", "Asked for", n.requested], ["conflict", "Sold twice", n.conflict], ["needs_details", "Details missing", n.needs_details], ["to_settle", "To settle", n.to_settle], ["past", "Over"], ["cancelled", "Cancelled"], ["all", "All"]]} />
      <Filters><SearchBox value={f.q} onChange={(q) => set({ q })} placeholder="Guest, mobile, home or number" className="sm:!w-80" /><Pick all="Every platform" value={f.platform} onChange={(platform) => set({ platform })} options={options(platforms.map((p) => [p.key, p.label]))} /></Filters>
      <DataTable list={list} testid="bookings-table" onRow={(b) => onOpen(b.id)} empty="No bookings here." columns={[
        { key: "code", label: "Number", m: "top" }, { key: "guest_name", label: "Guest", m: "title", render: (b) => <span className={b.needs_details ? "text-amber-700" : ""}>{known(b)}</span> }, { key: "property_title", label: "Home", m: "wide", render: (b) => b.property_title }, { key: "check_in", label: "Arrives", render: (b) => fmtDate(b.check_in) }, { key: "check_out", label: "Leaves", render: (b) => `${fmtDate(b.check_out)} (${plural(b.nights, "night")})` },
        { key: "platform", label: "Through", render: (b) => <Platform platform={b.platform} name={platforms.find((p) => p.key === b.platform)?.label} /> }, { key: "gross", label: "Guest pays", right: true, render: (b) => <>{inr(b.gross)}{b.amounts_estimated && <span className="block text-xs text-slate-500">estimate</span>}</> }, { key: "status", label: "Status", m: "badge", render: (b) => <StayBadge b={b} /> }]} />
    </div>
  );
}

export default function Stays() {
  const { can } = useAuth();
  const { refresh, counts } = useCounts();
  const w = can("shortstay", "w");
  const [f, set] = useFilters({ tab: "today", booking: "", new: "", show: "", status: "" });
  const [stamp, setStamp] = useState(0); // goes up when something changed, so every part asks again
  const [fresh, setFresh] = useState(null);
  const [close, setClose] = useState(null);
  const again = () => { setStamp((n) => n + 1); refresh(); };
  const booking = fresh || (f.new && w ? {} : null);
  // a link from the to-do page opens the right group
  useEffect(() => { if (SHOW[f.show]) set({ show: "", status: SHOW[f.show], tab: "bookings" }); }, [f.show, set]);
  return (
    <div>
      <PageHeader title="Short stays">
        {w && <button type="button" className="btn-line" onClick={() => setClose({})} data-testid="block-dates-btn">Close nights</button>}
        {w && <button type="button" className="btn-dark" onClick={() => setFresh({})} data-testid="new-booking-btn">New booking</button>}
      </PageHeader>
      <Tabs value={f.tab} onChange={(tab) => set({ tab, status: "", q: "", platform: "", frm: "", to: "" })} testid="stays-tab" items={[["today", "Today", (counts.stay_requests || 0) + (counts.stay_conflicts || 0)], ["calendar", "Calendar"], ["bookings", "Bookings"], ["homes", "Homes and prices"], ["performance", "How it goes"]]} />
      {f.tab === "calendar" ? <StayCalendar stamp={stamp} w={w} onBooking={(id) => set({ booking: id })} onNew={setFresh} onChange={again} />
        : f.tab === "bookings" ? <Bookings stamp={stamp} onOpen={(id) => set({ booking: id, page: f.page })} />
          : f.tab === "homes" ? <Homes w={w} onChange={again} /> : f.tab === "performance" ? <Suspense fallback={<Waiting />}><Performance /></Suspense>
            : <Today stamp={stamp} w={w} onOpen={(id) => set({ booking: id })} onChange={again} />}
      {f.booking && <Booking id={f.booking} onClose={() => set({ booking: "", page: f.page })} onChange={again} />}
      {booking && <NewBooking open start={booking} onClose={() => { setFresh(null); if (f.new) set({ new: "" }); }} onDone={again} />}
      <FormDialog open={!!close} onClose={() => setClose(null)} title="Close nights" note="Nobody can book them, here or on the platforms." submitLabel="Close them" initial={{ start: today(), end: addDays(today(), 1), reason: "owner_stay" }} onValues={(v, name) => (name === "start" && v.start && v.end <= v.start ? { end: addDays(v.start, 1) } : null)} fields={[{ name: "property_id", label: "Home", type: "find", kind: "home", required: true, full: true }, { name: "start", label: "From the night of", type: "date", required: true }, { name: "end", label: "Free again from", type: "date", required: true }, { name: "reason", label: "Why", type: "select", required: true, options: CLOSED }, { name: "note", label: "Note", max: 300 }]} onSubmit={async (v, once) => { await post("/short-stay/blocks", v, { once }); again(); }} />
    </div>
  );
}
