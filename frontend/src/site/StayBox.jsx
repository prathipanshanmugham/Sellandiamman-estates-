// Short stays: free dates from the calendar shared with Airbnb, Booking.com and the rest, the exact price for the
// chosen dates, and a request that the team confirms.
import { useMemo, useState } from "react";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { errMsg, post } from "../shared/api";
import { addDays, addMonths, daysBetween, fmtDay, inr, monthEnd, plural } from "../shared/format";
import { useGet } from "../shared/load";
import { ErrorBox } from "../shared/view";
import { Agree, Box, Refused, Sent, Trap } from "./Enquiry";
import { useHuman } from "./human";

const WEEK = ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"];
const inWords = (day) => new Date(`${day}T00:00:00Z`).toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "long", timeZone: "UTC" });

function Month({ month, stateOf, pick }) {
  const first = `${month}-01`;
  const blanks = (new Date(`${first}T00:00:00Z`).getUTCDay() + 6) % 7;
  const days = Array.from({ length: Number(monthEnd(month).slice(8)) }, (_, i) => addDays(first, i));
  const look = { end: "bg-slate-900 font-semibold text-white", inside: "bg-slate-200 text-slate-900", taken: "text-slate-400 line-through", off: "text-slate-300", free: "font-medium text-slate-800 hover:bg-slate-100" };
  return (
    <div className="grid grid-cols-7 gap-y-1 text-center">
      {WEEK.map((w) => <span key={w} className="py-1 text-xs text-slate-500">{w}</span>)}
      {Array.from({ length: blanks }, (_, i) => <span key={`b${i}`} />)}
      {days.map((d) => { const [state, can] = stateOf(d); return <button type="button" key={d} disabled={!can} onClick={() => pick(d)} aria-label={`${inWords(d)}${state === "taken" ? ", taken" : ""}`} aria-pressed={state === "end" || state === "inside"} className={`min-h-10 text-sm tabular ${look[state]}`} data-testid={`stay-day-${d}`}>{Number(d.slice(8))}</button>; })}
    </div>
  );
}

export default function StayBox({ p }) {
  const g = useGet(`/public/properties/${p.listing_id}/availability`);
  const human = useHuman();
  const [ahead, setAhead] = useState(0);
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [v, setV] = useState({ name: "", phone: "", email: "", guests: Math.min(2, p.max_guests || 2), message: "", consent: false, marketing_consent: false, website: "" });
  const [st, setSt] = useState({});
  const a = g.data;
  const taken = useMemo(() => { const s = new Set(); (a?.taken || []).forEach((r) => { for (let d = r.start; d < r.end; d = addDays(d, 1)) s.add(d); }); return s; }, [a]);
  const price = useGet(from && to ? `/public/properties/${p.listing_id}/quote` : null, { check_in: from, check_out: to, guests: Number(v.guests) || 1 });
  if (!a) return g.error ? <ErrorBox error={g.error} onRetry={g.reload} /> : <p className="py-10 text-center text-sm text-slate-500" role="status">Loading the free dates…</p>;

  const least = a.min_nights || 1;
  // leaving is possible until the first taken night after the arrival
  let limit = a.last_day;
  if (from && !to) for (let d = from; d < a.last_day; d = addDays(d, 1)) if (taken.has(d)) { limit = d; break; }
  const leaving = from && !to;
  const stateOf = (d) => {
    if (d === from || d === to) return ["end", true];
    if (from && to && d > from && d < to) return ["inside", true];
    if (d < a.today || d > a.last_day) return ["off", false];
    if (leaving && d > from) return d <= limit && daysBetween(from, d) >= least ? ["free", true] : [taken.has(d) ? "taken" : "off", false];
    return taken.has(d) ? ["taken", false] : ["free", true];
  };
  const pick = (d) => {
    setSt({});
    if (leaving && d > from) setTo(d);
    else { setFrom(d); setTo(""); }
  };
  const month = addMonths(a.today.slice(0, 7), ahead);
  const set = (k) => (e) => { const x = e.target.type === "checkbox" ? e.target.checked : e.target.value; setV((o) => ({ ...o, [k]: x })); };
  const q = price.data;
  const send = async (e) => {
    e.preventDefault();
    if (st.busy) return;
    if (human.missing) { setSt({ error: "Please answer the check above the button first." }); return; }
    setSt({ busy: true });
    try {
      setSt({ done: await post("/public/stay-request", { listing_id: p.listing_id, check_in: from, check_out: to, guests: Number(v.guests) || 1, name: v.name, phone: v.phone, email: v.email || null, message: v.message || null, consent: v.consent, marketing_consent: v.marketing_consent, website: v.website, cf_token: human.token }) });
    } catch (x) {
      human.again(); setSt({ error: errMsg(x) });
      if (x.status === 409) { g.reload(); setFrom(""); setTo(""); } // someone else took these dates meanwhile
    }
  };
  if (st.done) return <Sent title="We have your request" reference={st.done.reference} testid="stay-request-done">{plural(st.done.nights, "night")} from {fmtDay(from)}, {inr(st.done.estimate)}. We will call or write on WhatsApp to confirm. Your dates are kept for you only after that, and you pay nothing before.</Sent>;
  const line = (text, sum) => <div className="flex justify-between gap-4"><dt>{text}</dt><dd className="tabular">{sum}</dd></div>;
  return (
    <form onSubmit={send} className="space-y-4" data-testid="stay-box">
      <Trap value={v.website} onChange={set("website")} />
      <p className="text-sm text-slate-700" aria-live="polite" data-testid="stay-summary">{!from ? `Tap the day you arrive.${least > 1 ? ` At least ${least} nights.` : ""}` : !to ? `Arriving ${fmtDay(from)}. Now tap the day you leave.` : <><b>{fmtDay(from)}</b> to <b>{fmtDay(to)}</b> <button type="button" className="ml-1 underline" onClick={() => { setFrom(""); setTo(""); }}>Change</button></>}</p>
      <div>
        <div className="mb-1 flex items-center justify-between"><button type="button" className="rounded-sm p-2.5 hover:bg-slate-100 disabled:opacity-30" onClick={() => setAhead(ahead - 1)} disabled={!ahead} aria-label="The month before"><ChevronLeft size={18} /></button>
          <p className="text-sm font-semibold" aria-live="polite">{new Date(`${month}-01T00:00:00Z`).toLocaleDateString("en-IN", { month: "long", year: "numeric", timeZone: "UTC" })}</p>
          <button type="button" className="rounded-sm p-2.5 hover:bg-slate-100 disabled:opacity-30" onClick={() => setAhead(ahead + 1)} disabled={addMonths(month, 1) > a.last_day.slice(0, 7)} aria-label="The month after"><ChevronRight size={18} /></button></div>
        <Month month={month} stateOf={stateOf} pick={pick} />
      </div>
      <Box label={p.max_guests ? `Guests (up to ${p.max_guests})` : "Guests"}>{(id) => <input id={id} type="number" required min="1" max={p.max_guests || 50} inputMode="numeric" className="inp" value={v.guests} onChange={set("guests")} data-testid="stay-guests" />}</Box>
      {to ? <div className="border-y border-slate-200 py-3 text-sm text-slate-700" data-testid="stay-price">
        {q ? <dl className={`space-y-1 ${price.stale ? "opacity-50" : ""}`}>{line(plural(q.nights, "night"), inr(q.room))}{q.discount > 0 && line(`Longer stay, ${q.discount_pct}% less`, `−${inr(q.discount)}`)}{q.extra_guests > 0 && line("Extra guests", inr(q.extra_guests))}{q.cleaning_fee > 0 && line("Cleaning", inr(q.cleaning_fee))}
          <div className="flex justify-between gap-4 pt-1 font-semibold text-slate-900"><dt>Total</dt><dd className="tabular" data-testid="stay-total">{inr(q.total)}</dd></div></dl>
          : price.error ? <p className="text-red-800">{errMsg(price.error)}</p> : "Working out the price…"}
        {q && !q.available && <p className="mt-2 text-red-800">These dates were just taken. Please choose others.</p>}
      </div> : <p className="border-y border-slate-200 py-3 text-sm text-slate-700">{a.base_rate ? `From ${inr(a.base_rate)} a night` : "Ask us for the price"}{a.weekend_rate && a.weekend_rate !== a.base_rate ? `, ${inr(a.weekend_rate)} on Friday and Saturday` : ""}{a.cleaning_fee ? `, plus ${inr(a.cleaning_fee)} for cleaning` : ""}.</p>}
      {to && <>
        <Box label="Your name">{(id) => <input id={id} required minLength={2} maxLength={100} autoComplete="name" className="inp" value={v.name} onChange={set("name")} data-testid="stay-name" />}</Box>
        <Box label="Mobile number" hint="From abroad, start with + and the country code.">{(id) => <input id={id} type="tel" required minLength={10} maxLength={20} autoComplete="tel" className="inp" value={v.phone} onChange={set("phone")} data-testid="stay-phone" />}</Box>
        <Box label="Anything we should know (if you like)">{(id) => <textarea id={id} rows={2} maxLength={1000} className="inp" value={v.message} onChange={set("message")} />}</Box>
        <Agree checked={v.consent} onChange={set("consent")} testid="stay-consent">You may contact me about this stay. I have read</Agree>
        {human.check}
      </>}
      <Refused text={st.error} testid="stay-error" />
      <button className="btn-dark min-h-[2.75rem] w-full" disabled={!to || st.busy || (q && !q.available)} data-testid="stay-submit">{st.busy ? "Sending…" : to ? "Ask for these dates" : "Choose your dates first"}</button>
      {to && <p className="text-center text-xs text-slate-500">You pay nothing now. We confirm first.</p>}
    </form>
  );
}
