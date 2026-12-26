import { Link } from "react-router-dom";
import { Check, MessageSquarePlus } from "lucide-react";
import { post } from "../../shared/api";
import { FormDialog, useWindow } from "../../shared/form";
import { addDays, areaLabel, fmtDate, fmtDateTime, inr, inrShort, options, plural, priceLabel, today } from "../../shared/format";
import { useGet } from "../../shared/load";
import { useAuth } from "../../shared/session";
import { Badge, History, Line, Load, Section } from "../../shared/view";
import { Empty, Person, Pic, Title } from "../parts";

const KIND = { sale: "Purchase", rent: "Rental", lease: "Lease" };
const VISIT = { requested: ["amber", "Asked for"], scheduled: ["blue", "Planned"], completed: ["green", "Done"], cancelled: ["grey", "Cancelled"], no_show: ["grey", "Missed"] };

function Deal({ d }) {
  return (
    <section className="panel overflow-hidden" data-testid={`buyer-deal-${d.code}`}>
      <div className="flex items-center gap-3 border-b border-slate-100 p-3 sm:p-4"><Pic src={d.property?.images?.[0]} className="h-14 w-20 rounded-sm" /><div className="min-w-0"><p className="font-heading font-semibold">{d.property_title}</p><p className="text-xs text-slate-500">{KIND[d.deal_type] || "Deal"} {d.code}{d.property && ` · ${d.property.locality}, ${d.property.city}`}</p></div></div>
      <div className="space-y-5 p-4 sm:p-5">
        <ol className="grid grid-cols-4 gap-1" data-testid="deal-steps">{d.steps.map((s) => <li key={s.key} className="min-w-0"><span className={`block h-1.5 rounded-full ${s.done ? "bg-emerald-600" : s.current ? "bg-slate-900" : "bg-slate-200"}`} /><span className={`mt-1.5 block text-[11px] leading-tight sm:text-xs ${s.current ? "font-semibold text-slate-900" : "text-slate-500"}`}>{s.label}</span></li>)}</ol>
        <p className="text-sm text-slate-700">{d.agreed_value ? <>Price agreed: <b>{inr(d.agreed_value)}</b></> : "The price is being talked about."}{d.expected_close && !d.closed_at && ` We expect to finish by ${fmtDate(d.expected_close)}.`}{d.closed_at && ` Finished on ${fmtDate(d.closed_at)}.`}</p>
        {d.checklist.length > 0 && <div><p className="lbl">What is done</p><ul className="space-y-1.5 text-sm" data-testid="deal-checklist">{d.checklist.map((c) => <li key={c.item} className={`flex items-start gap-2 ${c.done ? "" : "text-slate-500"}`}><span className={`mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded-sm border ${c.done ? "border-emerald-600 bg-emerald-600 text-white" : "border-slate-300"}`}>{c.done && <Check size={11} />}</span>{c.item}</li>)}</ul></div>}
        {d.history.length > 0 && <details><summary className="tap cursor-pointer text-sm text-slate-600 underline">What happened so far</summary><div className="mt-2"><History items={[...d.history].reverse().map((h) => ({ text: h.event, meta: fmtDateTime(h.at) }))} /></div></details>}
        <div className="flex flex-wrap gap-2"><Link className="btn-line btn-sm" to={`/buyer/requests?new=1&kind=home_loan&property=${d.property_id}`}>Help with a loan</Link><Link className="btn-line btn-sm" to={`/buyer/requests?new=1&kind=registration&property=${d.property_id}`}>Help with papers and registration</Link></div>
      </div>
    </section>
  );
}

export default function BuyerHome() {
  const { user } = useAuth();
  const g = useGet("/buyer/overview");
  const win = useWindow();
  return (
    <div>
      <Title sub="Your home with Sellandiamman Estates">Hello, {user.name}</Title>
      <Load of={g} what="Your page">{(d) => {
        const planned = d.visits.filter((v) => ["requested", "scheduled"].includes(v.status));
        const past = d.visits.filter((v) => !planned.includes(v)).slice(0, 3);
        return (
          <div className="space-y-4 sm:space-y-6">
            {d.deals.map((x) => <Deal key={x.id} d={x} />)}
            <div className="grid items-start gap-4 sm:gap-6 lg:grid-cols-2">
              <Section title="Visits" testid="buyer-visits">{d.visits.length ? [...planned, ...past].map((v) => { const [tone, text] = VISIT[v.status] || ["grey", v.status]; return <Line key={v.id} title={v.property_title} sub={fmtDateTime(v.scheduled_at)} right={<Badge v="x" tone={tone} text={text} />} />; }) : <p className="text-sm text-slate-500">No visits yet. Choose a home below and ask for one.</p>}</Section>
              <div className="space-y-4 sm:space-y-6"><Person p={d.deals[0]?.agent || d.agent} title="Who looks after you" text="Hello, this is about my home." /><Section title="A question?"><Link to="/buyer/requests?new=1" className="btn-dark w-full"><MessageSquarePlus size={16} />Ask us</Link>{d.open_requests > 0 && <Link to="/buyer/requests" className="tap mt-3 text-sm text-slate-700 underline">{plural(d.open_requests, "open request")}</Link>}</Section></div>
            </div>
            <section data-testid="buyer-shortlist"><h2 className="mb-3 font-heading text-base font-semibold">Homes we chose for you</h2>
              {d.shortlist.length ? <div className="grid gap-3 sm:grid-cols-2 sm:gap-4 lg:grid-cols-3">{d.shortlist.map((p) => (
                <div key={p.id} className="panel flex flex-col overflow-hidden"><Pic src={p.images?.[0]} className="aspect-[16/9] w-full" /><div className="flex flex-1 flex-col p-4"><p className="font-heading font-semibold">{p.title}</p><p className="mt-0.5 text-xs text-slate-500">{[p.locality, p.city].filter(Boolean).join(", ")}</p><p className="mt-2 text-sm font-medium">{priceLabel(p)}</p><p className="text-xs text-slate-500">{[p.bedrooms && `${p.bedrooms} bedrooms`, areaLabel(p.built_area || p.plot_area, p.area_unit)].filter(Boolean).join(" · ")}</p>
                  <div className="mt-auto flex flex-wrap gap-2 pt-3"><button type="button" className="btn-dark btn-sm" onClick={() => win.open("visit", p)} data-testid={`ask-visit-${p.code}`}>Ask for a visit</button>{p.live && p.listing_id && <Link to={`/properties/${p.listing_id}`} className="btn-line btn-sm">Details</Link>}</div></div></div>))}</div>
                : <Empty>We put homes here that fit what you look for. You can also <Link to="/properties" className="underline">look around on the website</Link>.</Empty>}</section>
            {d.requirements.length > 0 && <Section title="What you are looking for" note="Has it changed? Tell us under Requests.">{d.requirements.map((r) => <Line key={r.code} title={[r.budget_max && `${r.budget_min ? `${inrShort(r.budget_min)} to ` : "up to "}${inrShort(r.budget_max)}`, r.preferred_locations].filter(Boolean).join(", ") || "Not said yet"} sub={r.requirements} />)}</Section>}
          </div>);
      }}</Load>
      <FormDialog {...win.is("visit")} title="Ask for a visit" note={win.data?.title} submitLabel="Ask" initial={{ date: addDays(today(), 1), slot: "morning" }} fields={[{ name: "date", label: "Day", type: "date", required: true, min: today(), max: addDays(today(), 90) }, { name: "slot", label: "When", type: "select", required: true, options: options([["morning", "Morning"], ["afternoon", "Afternoon"], ["evening", "Evening"]]) }, { name: "note", label: "Note", type: "textarea", rows: 2, max: 500 }]} onSubmit={async (v, once) => { await post("/buyer/visits", { ...v, property_id: win.data.id }, { once }); g.reload(); }}>{() => <p className="text-sm text-slate-600">We call you to agree on the exact time.</p>}</FormDialog>
    </div>
  );
}
