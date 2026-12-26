// One booking: who, when, the money, and what to do next.
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { patch, post } from "../../shared/api";
import { act, useDialog } from "../../shared/dialogs";
import { Fields, FormDialog, useWindow } from "../../shared/form";
import { addDays, fmtDate, fmtDateTime, fmtDay, inr, label, options, phoneText, plural, today } from "../../shared/format";
import { useDebounced, useGet, useShared } from "../../shared/load";
import { useAuth } from "../../shared/session";
import { Do, Facts, History, Load, Modal } from "../../shared/view";
import { More } from "../../shared/ui/more";
import { ContactButtons } from "../../shared/contact";
import { Platform, StayBadge } from "./parts";

const known = (name) => (name?.startsWith("Guest via") ? "" : name);
export const platformsOf = (list) => list.map((p) => [p.key, p.label]);

/** Works the price out from the home's own prices (weekends, seasons, long stays, extra guests). */
export function useQuote({ property_id: pid, check_in: from, check_out: to, guests, platform }) {
  const ask = useDebounced(pid && from && to && to > from ? JSON.stringify({ property_id: pid, check_in: from, check_out: to, guests: Number(guests) || 1, platform: platform || "direct" }) : "", 300);
  const [q, setQ] = useState({});
  useEffect(() => {
    if (!ask) { setQ({}); return undefined; }
    const stop = new AbortController();
    post("/short-stay/quote", JSON.parse(ask), { signal: stop.signal }).then((quote) => setQ({ quote }), (e) => { if (!stop.signal.aborted) setQ({ why: e.message }); });
    return () => stop.abort();
  }, [ask]);
  return q;
}
export function QuoteLines({ quote: q, ours = true }) {
  const rate = [...new Set(q.rows.map((r) => r.rate))];
  const lines = [[`${plural(q.nights, "night")}${rate.length === 1 ? ` at ${inr(rate[0])}` : ""}`, q.room], q.discount && [`Long stay, ${q.discount_pct}% less`, -q.discount], q.extra_guests && ["Extra guests", q.extra_guests], q.cleaning_fee && ["Cleaning", q.cleaning_fee]].filter(Boolean);
  const row = (k, v, strong) => <p key={k} className={`flex justify-between gap-3 ${strong ? "border-t border-slate-200 pt-1.5 font-semibold" : "text-slate-600"}`}><span>{k}</span><span className="tabular">{v < 0 ? `− ${inr(-v)}` : inr(v)}</span></p>;
  return <div className="space-y-1 rounded-sm bg-slate-50 p-3 text-sm" data-testid="quote-result">{lines.map(([k, v]) => row(k, v))}{row("The guest pays", q.total, true)}{ours && <>{q.platform_fee > 0 && row(`The platform takes ${q.platform_pct}%`, -q.platform_fee)}{row("Our fee", -q.management_fee)}{row("For the owner", q.owner_payout, true)}</>}</div>;
}

export function NewBooking({ open, onClose, start = {}, onDone }) {
  const platforms = useShared("/short-stay/platforms", []);
  return (
    <FormDialog open={open} onClose={onClose} title="New booking" submitLabel="Book it" ignore={["quote", "nights", "total"]} initial={{ platform: "direct", guests: 2, check_in: today(), check_out: addDays(today(), 1), own: false, ...start }}
      onValues={(v, name) => (name === "check_in" && v.check_in && v.check_out <= v.check_in ? { check_out: addDays(v.check_in, 1) } : null)}
      fields={[{ name: "property_id", label: "Home", type: "find", kind: "home", required: true, full: true, text: start.home }, { name: "check_in", label: "Arrives", type: "date", required: true }, { name: "check_out", label: "Leaves", type: "date", required: true }, { name: "guest_name", label: "Guest", required: true, max: 120 }, { name: "guest_phone", label: "Mobile", type: "tel", required: true }, { name: "guests", label: "How many", type: "number", required: true, min: 1, max: 50, step: 1 }, { name: "platform", label: "Booked through", type: "select", required: true, options: platformsOf(platforms) }, { name: "source_ref", label: "Number on the platform", max: 120, when: (v) => !["direct", "website"].includes(v.platform) }, { name: "guest_email", label: "Email", type: "email" }, { name: "notes", label: "Notes", type: "textarea", rows: 2 }]}
      onSubmit={async (v, once, all) => {
        const q = all.quote;
        const price = all.own ? { nightly_rate: Number(all.total) / Math.max(1, all.nights), room_total: Number(all.total), cleaning_fee: 0, discount: 0 } : q && { nightly_rate: q.avg_rate, room_total: q.room + q.extra_guests, discount: q.discount, cleaning_fee: q.cleaning_fee };
        if (!price || !(price.room_total > 0)) throw new Error("Set the price of the stay.");
        await post("/bookings", { ...v, ...price }, { once });
        await onDone();
      }}>{(v, change) => <Price v={v} change={change} />}</FormDialog>
  );
}
function Price({ v, change }) {
  const { quote, why } = useQuote(v);
  useEffect(() => { change({ quote: quote || null, nights: quote?.nights || 1, ...(quote && !v.own ? { total: quote.total } : {}) }); }, [quote]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <div className="space-y-3">
      {why && <p className="rounded-sm bg-amber-50 p-3 text-sm text-amber-900">{why}</p>}
      {quote?.taken && <p className="rounded-sm bg-red-50 p-3 text-sm text-red-900" data-testid="nights-taken">{quote.taken}.</p>}
      {quote && !v.own && <QuoteLines quote={quote} ours={false} />}
      <label className="tap flex items-center gap-2 text-sm"><input type="checkbox" checked={!!v.own} onChange={(e) => change({ own: e.target.checked })} />Another price was agreed</label>
      {v.own && <Fields values={v} set={(k, x) => change({ [k]: x })} fields={[{ name: "total", label: "The guest pays for the whole stay", type: "money", required: true, min: 1 }]} />}
    </div>
  );
}

export function Booking({ id, onClose, onChange }) {
  const { can } = useAuth();
  const { ask, confirm } = useDialog();
  const g = useGet(`/bookings/${id}`);
  const win = useWindow();
  const w = can("shortstay", "w");
  const again = async () => { await g.reload(); onChange(); };
  const move = (status, said, more = {}) => act(async () => { await patch(`/bookings/${id}/status`, { status, ...more }); await again(); }, said);
  return (
    <Modal open onClose={onClose} title={g.data ? known(g.data.guest_name) || `Guest through ${label(g.data.platform)}` : "Booking"} note={g.data && `${g.data.code} · ${g.data.property_title}`} wide>
      <Load of={g} what="This booking" compact>{(b) => {
        const own = !b.channel_id;
        const over = ["cancelled", "declined"].includes(b.status);
        const open = !b.settled && !over;
        const early = b.status === "confirmed" && b.check_in > today();
        const decline = async () => { const reason = await ask({ title: "Decline this request?", body: "Tell the guest yourself, by phone or WhatsApp.", label: "Why (for us)", required: false, okLabel: "Decline", tone: "danger" }); if (reason !== null) move("declined", "Declined", { reason }); };
        const undo = async () => { const reason = await ask({ title: "Undo the settlement?", body: "The entries in the ledger are taken back, and the stay can be corrected.", label: "Why", okLabel: "Undo it", tone: "danger", min: 3 }); if (reason && await act(() => post(`/bookings/${id}/undo-settlement`, { reason }), "Undone")) again(); };
        const settle = async () => { if (await confirm({ title: "Settle this stay?", body: `Our fee is ${inr(b.management_fee)}. ${inr(b.owner_payout)} goes into the owner's next statement.`, okLabel: "Settle it" })) act(async () => { await post(`/bookings/${id}/settle`); await again(); }, "Settled"); };
        const leave = async () => { if (b.check_out > today() && !await confirm({ title: "Leaving early?", body: `They were booked until ${fmtDate(b.check_out)}. The nights left can be sold again.`, okLabel: "Yes, they left" })) return; move("completed", "They left. The cleaning is due today."); };
        return (
          <div className="space-y-4" data-testid="booking-detail">
            {b.status === "conflict" && <p className="rounded-sm bg-red-50 p-3 text-sm text-red-900">These nights were sold twice: another booking holds them. Move or cancel one of the two on its platform, then confirm or cancel this one.</p>}
            {b.status === "requested" && <p className="rounded-sm bg-amber-50 p-3 text-sm text-amber-900">The guest asked for this on the website. The nights are not held yet. Call them, take the advance, then confirm.</p>}
            {b.needs_details && !over && <p className="rounded-sm bg-amber-50 p-3 text-sm text-amber-900">The platform&apos;s calendar sends only the dates. Copy the guest&apos;s name, mobile and the amounts from the platform.</p>}
            <div className="flex flex-wrap items-center gap-2"><StayBadge b={b} testid="booking-status" /><span className="text-sm text-slate-600">{fmtDay(b.check_in)} to {fmtDay(b.check_out)}, {plural(b.nights, "night")}, {plural(b.guests, "guest")}</span></div>
            {w && <div className="flex flex-wrap gap-2">
              {b.status === "requested" && <><Do className="btn-dark btn-sm" onClick={() => move("confirmed", "Confirmed. The other platforms close these nights at their next look.")} data-testid="booking-confirm-btn">Confirm</Do><Do className="btn-line btn-sm" onClick={decline}>Decline</Do></>}
              {b.status === "conflict" && <Do className="btn-dark btn-sm" onClick={() => move("confirmed", "Confirmed")} data-testid="booking-resolve-btn">It is solved: confirm</Do>}
              {b.status === "confirmed" && !early && <Do className="btn-dark btn-sm" onClick={() => move("checked_in", "Checked in")} data-testid="checkin-btn">Check in</Do>}
              {b.status === "checked_in" && <Do className="btn-dark btn-sm" onClick={leave} data-testid="checkout-btn">Check out</Do>}
              {b.can_settle && <Do className="btn-dark btn-sm" disabled={b.amounts_estimated} onClick={settle} data-testid="settle-booking-btn">Settle with the owner</Do>}
              {open && <button type="button" className={b.needs_details || (b.can_settle && b.amounts_estimated) ? "btn-dark btn-sm" : "btn-line btn-sm"} onClick={() => win.open("edit")} data-testid="booking-edit-btn">Guest and amounts</button>}
              <ContactButtons phone={b.guest_phone} text={`Hello ${known(b.guest_name)}, about your stay at ${b.property_title} from ${fmtDate(b.check_in)}.`} />
              <More small items={[open && own && ["confirmed", "checked_in", "requested"].includes(b.status) && ["Change the dates", () => win.open("dates")], ["Note a problem", async () => { const note = await ask({ title: "What happened?", label: "Problem", type: "textarea", okLabel: "Note it" }); if (note) act(async () => { await post(`/bookings/${id}/issues`, { note }); await again(); }, "Noted"); }], b.status === "confirmed" && !early && ["The guest did not come", () => win.open("noshow")], b.status === "no_show" && !b.settled && ["They came after all", () => move("confirmed", "Confirmed again")], b.settled && !b.statement_id && can("finance", "w") && ["Undo the settlement", undo], ["confirmed", "conflict", "requested"].includes(b.status) && ["Cancel the booking", () => win.open("cancel"), { danger: true, testid: "cancel-booking-btn" }]]} />
            </div>}
            {b.can_settle && b.amounts_estimated && <p className="text-sm text-amber-800">The amounts are still our estimate. Enter the real ones from the platform, then settle.</p>}
            <Facts items={[["Booked through", <Platform key="p" platform={b.platform} />], b.source_ref && ["Number there", b.source_ref], w && ["Mobile", phoneText(b.guest_phone)], b.guest_email && ["Email", b.guest_email], ["Home", can("properties") ? <Link key="h" className="underline" to={`/erp/properties/${b.property_id}`}>{b.property_title}</Link> : b.property_title], ["Booked on", fmtDateTime(b.created_at)]]} />
            <dl className="rounded-sm border border-slate-200 px-3 py-2 text-sm">{[["The guest pays", b.gross, true], b.platform_fee > 0 && ["The platform takes", -b.platform_fee], b.operating_costs > 0 && ["Costs of the stay", -b.operating_costs], [`Our fee (${b.mgmt_fee_pct}%)`, -b.management_fee], ["For the owner", b.owner_payout, true]].filter(Boolean).map(([k, v, strong]) => <div key={k} className={`flex justify-between gap-3 py-1 ${strong ? "font-semibold" : "text-slate-600"}`}><dt>{k}{b.amounts_estimated && strong ? " (estimate)" : ""}</dt><dd className="tabular" data-testid={k.startsWith("Our") ? "booking-mgmt-fee" : k.startsWith("For") ? "booking-owner-payout" : undefined}>{v < 0 ? `− ${inr(-v)}` : inr(v)}</dd></div>)}
              {b.settled && <p className="border-t border-slate-100 pt-1.5 text-xs text-slate-500">Settled{b.statement_id ? ", and in the owner's statement" : ". It goes into the owner's next statement"}.</p>}{b.refund_amount > 0 && <p className="text-xs text-slate-500">{inr(b.refund_amount)} given back.</p>}</dl>
            {b.cancel_reason && <p className="text-sm text-slate-700">Cancelled because: {b.cancel_reason}</p>}
            {b.notes && <p className="whitespace-pre-line text-sm text-slate-700">{b.notes}</p>}
            {b.issues?.length > 0 && <History items={[...b.issues].reverse().map((x) => ({ text: x.note, meta: `${x.by} · ${fmtDateTime(x.at)}` }))} />}
            {b.channel_id && !over && <p className="text-xs text-slate-500">It came from the platform&apos;s calendar. When it disappears there, it is cancelled here by itself.</p>}
            <FormDialog {...win.is("edit")} title="Guest and amounts" edit initial={{ ...b, guest_name: known(b.guest_name), room_total: b.room_total ?? Math.round(b.nightly_rate * b.nights * 100) / 100 }} note={b.amounts_estimated ? "The amounts are estimates. Correct them from the platform's payout, or save to say that they are right." : undefined}
              fields={[{ name: "guest_name", label: "Guest", required: true }, { name: "guest_phone", label: "Mobile", type: "tel", required: true }, { name: "guest_email", label: "Email", type: "email" }, { name: "guests", label: "How many", type: "number", required: true, min: 1, max: 50, step: 1 }, { name: "room_total", label: `Room, ${plural(b.nights, "night")} together`, type: "money", required: true, min: 1 }, { name: "discount", label: "Discount", type: "money", min: 0 }, { name: "cleaning_fee", label: "Cleaning, paid by the guest", type: "money", min: 0 }, { name: "platform_fee", label: "The platform takes", type: "money", min: 0, when: (v) => !["direct", "website"].includes(v.platform) }, { name: "operating_costs", label: "Costs of the stay", type: "money", min: 0, hint: "Welcome kit, laundry and so on" }, { name: "mgmt_fee_pct", label: "Our fee, %", type: "number", min: 0, max: 100 }, { name: "source_ref", label: "Number on the platform", when: (v) => !["direct", "website"].includes(v.platform) }, { name: "notes", label: "Notes", type: "textarea" }]}
              onSubmit={async (v, once, all) => { const zero = Object.fromEntries(["discount", "cleaning_fee", "platform_fee", "operating_costs"].filter((k) => k in v && v[k] === null).map((k) => [k, 0])); await patch(`/bookings/${id}`, { ...v, ...zero, ...(b.amounts_estimated ? { room_total: Number(all.room_total) } : {}) }); await again(); }}>{() => null}</FormDialog>
            <FormDialog {...win.is("dates")} title="Change the dates" edit initial={{ check_in: b.check_in, check_out: b.check_out }} fields={[{ name: "check_in", label: "Arrives", type: "date", required: true }, { name: "check_out", label: "Leaves", type: "date", required: true }]} onSubmit={async (v) => { await patch(`/bookings/${id}`, v); await again(); }}>{() => <p className="text-sm text-slate-600">The room is then charged at {inr(b.nightly_rate)} a night. Correct the amounts afterwards if something else was agreed.</p>}</FormDialog>
            <FormDialog {...win.is("noshow")} title="The guest did not come" submitLabel="Record it" note="The nights left can be sold again." initial={{ kept_amount: "" }} fields={[{ name: "kept_amount", label: "Money we keep", type: "money", min: 0, max: b.gross, full: true, hint: "It is shared with the owner like any stay. Blank: nothing." }]} onSubmit={async (v) => { await patch(`/bookings/${id}/status`, { status: "no_show", kept_amount: v.kept_amount || 0 }); await again(); }} />
            <FormDialog {...win.is("cancel")} title="Cancel the booking" tone="danger" submitLabel="Cancel it" note={own ? "Tell the guest yourself." : "Cancel it on the platform too."} initial={{ refund_amount: "", kept_amount: "" }} fields={[{ name: "reason", label: "Why", required: true, full: true }, { name: "refund_amount", label: "Money given back", type: "money", min: 0, max: b.gross, hint: can("shortstay", "a") ? "" : "A director approves it." }, { name: "kept_amount", label: "Money we keep", type: "money", min: 0, max: b.gross }]} onSubmit={async (v) => { const r = await post(`/bookings/${id}/cancel`, { reason: v.reason, refund_amount: v.refund_amount || 0, kept_amount: v.kept_amount || 0 }); act(async () => r, r?.approval_required ? "Sent to a director for approval" : "Cancelled"); await again(); }} />
          </div>);
      }}</Load>
    </Modal>
  );
}
export const CLOSED = options([["owner_stay", "The owner stays there"], ["maintenance", "Repairs or cleaning"], ["hold", "Kept for a guest"], ["other", "Something else"]]);
