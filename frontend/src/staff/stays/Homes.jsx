// The homes: their prices, and the calendar links that keep every platform in step.
import { useState } from "react";
import { Link } from "react-router-dom";
import { Plus, Trash2, Upload } from "lucide-react";
import { patch, post, put } from "../../shared/api";
import { act, useDialog } from "../../shared/dialogs";
import { Fields, FormDialog, FormError, useForm, useWindow } from "../../shared/form";
import { addDays, fmtDate, fmtDateTime, inr, plural, today } from "../../shared/format";
import { photo } from "../../shared/links";
import { useGet, useShared } from "../../shared/load";
import { Badge, Do, Load, Modal } from "../../shared/view";
import { More } from "../../shared/ui/more";
import { platformsOf, QuoteLines, useQuote } from "./Booking";
import { Platform } from "./parts";

const read = (r) => (r.ok ? `${plural(r.events, "entry", "entries")} read: ${r.created} new, ${r.updated} changed, ${r.cancelled} cancelled, ${r.blocks} closed, ${plural(r.conflicts, "clash", "clashes")}.` : `The calendar could not be read: ${r.error}`);

function Prices({ home, w, platforms, onDone, onClose }) {
  const p = home.pricing;
  const f = useForm({ ...p, weekend_rate: p.weekend_rate ?? "", seasons: p.seasons || [] });
  const { confirm } = useDialog();
  const v = f.values;
  const [ask, setAsk] = useState({ property_id: home.id, check_in: addDays(today(), 7), check_out: addDays(today(), 9), guests: 2, platform: "direct" });
  const { quote, why } = useQuote(ask);
  const season = (i, change) => f.set("seasons", v.seasons.map((s, j) => (j === i ? { ...s, ...change } : s)));
  const n = (x) => (x === "" || x == null ? null : Number(x));
  const save = async (e) => { e.preventDefault(); if (await f.send(() => put(`/short-stay/units/${home.id}/pricing`, { base_rate: n(v.base_rate), weekend_rate: n(v.weekend_rate), cleaning_fee: n(v.cleaning_fee) || 0, min_nights: n(v.min_nights) || 1, weekly_discount_pct: n(v.weekly_discount_pct) || 0, monthly_discount_pct: n(v.monthly_discount_pct) || 0, included_guests: n(v.included_guests) || 1, extra_guest_fee: n(v.extra_guest_fee) || 0, seasons: v.seasons.map((s) => ({ ...s, rate: Number(s.rate) })) }))) { f.reset(v); act(async () => true, "Prices saved"); onDone(); } };
  const close = async () => { if (!f.changed || await confirm({ title: "Close without saving?", body: "The new prices will be lost.", okLabel: "Close", cancelLabel: "Keep editing", tone: "danger" })) onClose(); };
  const field = (name, label, more = {}) => ({ name, label, type: "money", min: 0, readOnly: !w, ...more });
  return (
    <Modal open onClose={close} title={`Prices of ${home.title}`} note="For bookings through us and the website. Set the same ones on each platform yourself." wide>
      <div className="grid items-start gap-6 lg:grid-cols-[1.4fr_1fr]">
        <form onSubmit={save} className="space-y-4" data-testid="stay-pricing">
          <Fields values={v} set={f.set} fields={[field("base_rate", "A night", { required: true, min: 1 }), field("weekend_rate", "Friday and Saturday nights", { hint: "Blank: like the other nights" }), field("cleaning_fee", "Cleaning, for each stay"), { name: "min_nights", label: "At least this many nights", type: "number", min: 1, max: 60, step: 1, readOnly: !w }, { name: "weekly_discount_pct", label: "7 nights or more: % less", type: "number", min: 0, max: 60, readOnly: !w }, { name: "monthly_discount_pct", label: "28 nights or more: % less", type: "number", min: 0, max: 70, readOnly: !w }, { name: "included_guests", label: "Guests in the price", type: "number", min: 1, max: 50, step: 1, readOnly: !w }, field("extra_guest_fee", "Each guest more, a night")]} />
          <div><p className="lbl">Festivals and seasons</p>
            <div className="space-y-2">{v.seasons.map((s, i) => (
              <div key={i} className="grid grid-cols-2 gap-2 rounded-sm bg-slate-50 p-2 sm:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)_minmax(0,1fr)_minmax(0,.8fr)_auto]">
                <input className="inp col-span-2 sm:col-span-1" required placeholder="Pongal" value={s.name} disabled={!w} onChange={(e) => season(i, { name: e.target.value })} aria-label="Name" /><input type="date" required className="inp" value={s.start} disabled={!w} onChange={(e) => season(i, { start: e.target.value })} aria-label="First night" /><input type="date" required min={s.start} className="inp" value={s.end} disabled={!w} onChange={(e) => season(i, { end: e.target.value })} aria-label="Last night" />
                <input type="number" required min="1" className="inp" placeholder="₹ a night" value={s.rate} disabled={!w} onChange={(e) => season(i, { rate: e.target.value })} aria-label="Price a night" />{w && <button type="button" className="justify-self-end p-2 text-slate-500 hover:text-red-700" onClick={() => f.set("seasons", v.seasons.filter((_, j) => j !== i))} aria-label="Remove"><Trash2 size={15} /></button>}</div>))}</div>
            {w && <button type="button" className="btn-line btn-sm mt-2" onClick={() => f.set("seasons", [...v.seasons, { name: "", start: today(), end: addDays(today(), 3), rate: v.base_rate }])}><Plus size={14} />Add one</button>}</div>
          <FormError error={f.error} />
          {w && <button className="btn-dark" disabled={!f.changed || f.busy} data-testid="save-pricing-btn">{f.busy ? "Saving…" : "Save the prices"}</button>}
        </form>
        <div className="space-y-3 rounded-sm border border-slate-200 p-3"><p className="font-heading text-sm font-semibold">What would a stay cost?</p>
          <Fields values={ask} set={(k, x) => setAsk((s) => ({ ...s, [k]: x }))} fields={[{ name: "check_in", label: "Arrives", type: "date" }, { name: "check_out", label: "Leaves", type: "date" }, { name: "guests", label: "Guests", type: "number", min: 1, step: 1 }, { name: "platform", label: "Through", type: "select", required: true, options: platformsOf(platforms) }]} />
          {f.changed && <p className="text-xs text-amber-800">Worked out with the saved prices, not the new ones.</p>}
          {why && <p className="text-sm text-red-800">{why}</p>}{quote && <QuoteLines quote={quote} />}</div>
      </div>
    </Modal>
  );
}

export default function Homes({ w, onChange }) {
  const g = useGet("/short-stay/units");
  const links = useGet("/short-stay/channels");
  const platforms = useShared("/short-stay/platforms", []);
  const { notice, confirm } = useDialog();
  const win = useWindow();
  const [priced, setPriced] = useState(null);
  const again = async () => { await Promise.all([g.reload(), links.reload()]); onChange(); };
  const sync = (c) => act(async () => { const r = await post(`/short-stay/channels/${c.id}/sync`); await again(); await notice({ title: r.ok ? `${c.label}: up to date` : `${c.label}: did not work`, body: read(r) }); });
  const fromFile = (c, e) => { const file = e.target.files[0]; e.target.value = ""; if (file) act(async () => { const r = await post(`/short-stay/channels/${c.id}/import-text`, { ics: await file.text() }); await again(); await notice({ title: `${c.label}: file read`, body: read(r) }); }); };
  const ours = (c) => notice({ title: `Our calendar for ${c.label}`, body: `Paste this link in ${c.label}, where it says “import calendar” or “sync calendars”. It shows only which nights are taken, never a name.`, copy: c.export_url });
  const renew = async (c) => { if (await confirm({ title: "Make a new link?", body: `The old one stops working. Paste the new one in ${c.label} at once, or nights could be sold twice.`, okLabel: "Make a new link", tone: "danger" })) act(async () => { const r = await post(`/short-stay/channels/${c.id}/rotate-link`); await again(); await notice({ title: `New link for ${c.label}`, body: "Paste it on the platform now.", copy: r.export_url }); }); };
  return (
    <Load of={g}>{(homes) => (
      <div className="space-y-4" data-testid="stay-channels">
        {!homes.length && <p className="panel p-8 text-center text-sm text-slate-500">No homes for short stays yet. Add a property that is “Short stay”.</p>}
        {homes.map((u) => {
          const mine = (links.data || []).filter((c) => c.property_id === u.id);
          const more = platforms.filter((p) => !["direct", "website"].includes(p.key) && !mine.some((c) => c.platform === p.key));
          return (
            <section key={u.id} className="panel" data-testid={`unit-${u.code}`}>
              <div className="flex flex-wrap items-center gap-3 border-b border-slate-100 p-3 sm:p-4">
                <img src={photo(u.images?.[0], 480)} alt="" className="h-14 w-20 rounded-sm object-cover" loading="lazy" />
                <div className="min-w-0 flex-1 basis-40"><p className="font-heading font-semibold"><Link className="hover:underline" to={`/erp/properties/${u.id}`}>{u.title}</Link></p><p className="text-xs text-slate-500">{u.locality} · {inr(u.pricing.base_rate)} a night · next 30 days {u.occupancy_30d}% full{u.next_booking ? ` · next guest ${fmtDate(u.next_booking.check_in)}` : ""}</p>
                  {(u.needs_details > 0 || u.conflicts > 0) && <p className="mt-1 flex flex-wrap gap-1.5">{u.conflicts > 0 && <Badge v="x" tone="red" text={`${u.conflicts} sold twice`} />}{u.needs_details > 0 && <Badge v="x" tone="amber" text={`${u.needs_details} without details`} />}</p>}</div>
                <div className="flex w-full gap-2 sm:w-auto"><button type="button" className="btn-line btn-sm" onClick={() => setPriced(u)} data-testid={`prices-${u.code}`}>Prices</button>{w && more.length > 0 && <button type="button" className="btn-line btn-sm" onClick={() => win.open("add", { u, more })} data-testid={`add-platform-${u.code}`}>Add a platform</button>}</div>
              </div>
              {!mine.length && <p className="px-4 py-3 text-sm text-slate-500">On no platform yet.</p>}
              <ul className="divide-y divide-slate-100 px-3 sm:px-4">{mine.map((c) => (
                <li key={c.id} className="flex flex-wrap items-center gap-x-3 gap-y-2 py-3 text-sm">
                  <div className="min-w-0 flex-1 basis-52"><p className="flex flex-wrap items-center gap-2 font-medium"><Platform platform={c.platform} name={c.label} />{c.active === false && <Badge v="paused" tone="grey" />}</p>
                    <p className={`mt-0.5 text-xs ${c.active !== false && (!c.ical_import_url || c.last_sync_status === "failed") ? "text-red-700" : "text-slate-500"}`}>{!c.ical_import_url ? "Their calendar is not linked yet: nights sold there are not closed here." : c.last_sync_status === "failed" ? `Not read since ${fmtDateTime(c.last_sync_at)}: ${c.last_sync_error}` : c.last_sync_at ? `Read ${fmtDateTime(c.last_sync_at)}` : "Linked, not read yet"} · they take {c.commission_pct}%</p></div>
                  {w && <div className="flex flex-wrap gap-2">{!c.ical_import_url && <button type="button" className="btn-dark btn-sm" onClick={() => win.open("edit", c)}>Link their calendar</button>}{c.ical_import_url && c.active !== false && <Do className="btn-line btn-sm" busyText="Looking…" onClick={() => sync(c)} data-testid={`sync-${c.platform}`}>Look now</Do>}<button type="button" className="btn-line btn-sm" onClick={() => ours(c)} data-testid={`copy-export-${c.platform}`}>Our link for them</button>
                    <More name="" items={[["Edit", () => win.open("edit", c)], ["Read a calendar file (.ics)", () => document.getElementById(`ics-${c.id}`).click()], ["Make a new link for them", () => renew(c)], c.listing_url && ["Open the listing", () => window.open(c.listing_url, "_blank", "noopener")], [c.active === false ? "Use it again" : "Pause it", () => act(async () => { await patch(`/short-stay/channels/${c.id}`, { active: c.active === false }); await again(); }, c.active === false ? "In use again" : "Paused")]]} /><input id={`ics-${c.id}`} type="file" accept=".ics,text/calendar" className="hidden" onChange={(e) => fromFile(c, e)} /></div>}
                </li>))}</ul>
            </section>);
        })}
        {homes.length > 0 && <p className="flex items-start gap-2 text-xs text-slate-500"><Upload size={14} className="mt-0.5 shrink-0" />Each platform needs two links: theirs here, ours there. Then a night sold on one is closed on all, usually within the hour.</p>}
        {priced && <Prices key={priced.id} home={homes.find((h) => h.id === priced.id) || priced} w={w} platforms={platforms} onDone={again} onClose={() => setPriced(null)} />}
        <FormDialog {...win.is("add")} title="Add a platform" note={win.data?.u?.title} initial={{}} onValues={(v, name) => (name === "platform" ? { commission_pct: platforms.find((p) => p.key === v.platform)?.commission_pct } : null)} fields={[{ name: "platform", label: "Platform", type: "select", required: true, options: platformsOf(win.data?.more || []) }, { name: "commission_pct", label: "They take, %", type: "number", min: 0, max: 60 }, { name: "ical_import_url", label: "Link of their calendar", type: "url", full: true, placeholder: "https://….ics", hint: "In the platform: calendar, export calendar. It can wait." }, { name: "listing_url", label: "Address of the listing", type: "url", full: true, placeholder: "https://" }]} onSubmit={async (v, once) => { await post("/short-stay/channels", { ...v, property_id: win.data.u.id }, { once }); await again(); }} />
        <FormDialog {...win.is("edit")} title={win.data?.label || ""} edit initial={win.data || {}} fields={[{ name: "ical_import_url", label: "Link of their calendar", type: "url", full: true, placeholder: "https://….ics", hint: "In the platform: calendar, export calendar. We read it every 15 minutes." }, { name: "commission_pct", label: "They take, %", type: "number", min: 0, max: 60 }, { name: "listing_url", label: "Address of the listing", type: "url", placeholder: "https://" }]} onSubmit={async (v) => { await patch(`/short-stay/channels/${win.data.id}`, v); await again(); }} />
      </div>)}</Load>
  );
}
