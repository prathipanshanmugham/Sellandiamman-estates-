import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { MessageCircle } from "lucide-react";
import { patch, post } from "../../shared/api";
import { SITE_URL } from "../../shared/base";
import { act, useDialog } from "../../shared/dialogs";
import { FormDialog, staffFor, useWindow } from "../../shared/form";
import { fmtDate, fmtDateTime, inrShort, label, nowLocal, options, phoneText, plural, priceLabel } from "../../shared/format";
import { waLink } from "../../shared/links";
import { useGet } from "../../shared/load";
import { useAuth } from "../../shared/session";
import { Badge, Do, Facts, History, Line, Load, PageHeader, Section } from "../../shared/view";
import { More } from "../../shared/ui/more";
import { useCounts } from "../Layout";
import { DEAL_TYPES, LOST, OPEN_STAGES, VISIT_TIMES } from "../parts/choices";
import { ContactButtons } from "../../shared/contact";
import { DocsPanel } from "../parts/Documents";
import { leadFields } from "./Leads";

function Matches({ lead, onShared }) {
  const { can } = useAuth();
  const g = useGet(`/leads/${lead.id}/matches`, { at: lead.updated_at });
  const [chosen, setChosen] = useState([]);
  const w = can("leads", "w") && !!lead.phone;
  const rows = g.data || [];
  const picked = rows.filter((p) => chosen.includes(p.id));
  const text = `Hello ${lead.name}, these properties match what you asked for:\n${picked.map((p) => `• ${p.title}, ${priceLabel(p)}${p.live ? `\n  ${SITE_URL}/properties/${p.listing_id}` : ""}`).join("\n")}\n\nReply here to see one of them. Sellandiamman Estates`;
  // a real link, so no pop-up blocker stops it; the click also records what was sent
  const record = () => act(async () => { await post(`/leads/${lead.id}/share-listings`, { property_ids: chosen }); setChosen([]); onShared(); }, `Noted: ${plural(chosen.length, "listing")} sent`);
  return (
    <Section title="Homes that fit" testid="matches-section" actions={w && chosen.length > 0 && <a className="btn-dark btn-sm" href={waLink(lead.phone, text)} target="_blank" rel="noopener noreferrer" onClick={record} data-testid="share-matches-btn"><MessageCircle size={14} />Send {chosen.length} on WhatsApp</a>}>
      <Load of={g} compact>{() => (!rows.length ? <p className="text-sm text-slate-500">Nothing fits yet. This list follows the wish, places and budget of the enquiry.</p>
        : <ul className="divide-y divide-slate-100">{rows.slice(0, 12).map((p) => (
          <li key={p.id} className="flex items-start gap-3 py-2.5">
            {w && <input type="checkbox" className="mt-1 h-4 w-4 shrink-0" checked={chosen.includes(p.id)} onChange={(e) => setChosen(e.target.checked ? [...chosen, p.id] : chosen.filter((x) => x !== p.id))} aria-label={`Choose ${p.title}`} data-testid={`match-check-${p.code}`} />}
            <div className="min-w-0 flex-1"><Link to={`/erp/properties/${p.id}`} className="text-sm font-medium text-slate-900 hover:underline">{p.title}</Link>
              <p className="text-xs text-slate-500">{p.code} · {priceLabel(p)} · {p.locality}, {p.city}{p.live ? "" : " · not on the website yet"}</p>
              {p.reasons?.length > 0 && <p className="mt-0.5 text-xs text-emerald-800">Fits: {p.reasons.join(", ")}</p>}</div>
            {p.shared && <span className="shrink-0 text-xs text-slate-500">Sent</span>}
          </li>))}</ul>)}</Load>
    </Section>
  );
}

function Visits({ lead, w, reload, open }) {
  const { ask } = useDialog();
  const set = async (v, status, said) => { if (await act(() => patch(`/site-visits/${v.id}`, { status }), said)) reload(); };
  const done = async (v) => { const feedback = await ask({ title: "How did it go?", label: "What the customer said", type: "textarea", required: false, okLabel: "Visit is done" }); if (feedback !== null && await act(() => patch(`/site-visits/${v.id}`, { status: "completed", feedback }), "Visit is done")) reload(); };
  return (
    <Section title="Site visits" testid="site-visits-section" actions={w && <button type="button" className="btn-line btn-sm" onClick={() => open("visit")} data-testid="schedule-visit-btn">Plan a visit</button>}>
      {!lead.site_visits.length && <p className="text-sm text-slate-500">No visits yet.</p>}
      <ul className="divide-y divide-slate-100">{lead.site_visits.map((v) => (
        <li key={v.id} className="py-2.5 text-sm">
          <div className="flex items-start justify-between gap-2"><Link to={`/erp/properties/${v.property_id}`} className="min-w-0 font-medium hover:underline">{v.property_title}</Link><Badge v={v.status} /></div>
          <p className="mt-0.5 text-xs text-slate-500">{v.status === "requested" ? `Asked for ${fmtDate(v.scheduled_at)} ${VISIT_TIMES[v.preferred_slot] || ""}` : fmtDateTime(v.scheduled_at)}{v.notes ? ` · ${v.notes}` : ""}</p>
          {v.feedback && <p className="mt-1 text-sm text-slate-700">{v.feedback}</p>}
          {w && v.status === "requested" && <div className="mt-2 flex flex-wrap gap-2"><button type="button" className="btn-dark btn-sm" onClick={() => open("confirm", v)} data-testid={`confirm-visit-${v.id}`}>Confirm a time</button><Do className="btn-line btn-sm" onClick={() => set(v, "cancelled", "Request declined")}>Decline</Do></div>}
          {w && v.status === "scheduled" && <div className="mt-2 flex flex-wrap gap-2"><Do className="btn-dark btn-sm" onClick={() => done(v)} data-testid={`complete-visit-${v.id}`}>Visit is done</Do><button type="button" className="btn-line btn-sm" onClick={() => open("confirm", v)}>Another time</button><Do className="btn-line btn-sm" onClick={() => set(v, "no_show", "Marked: they did not come")}>They did not come</Do><Do className="btn-line btn-sm" onClick={() => set(v, "cancelled", "Visit cancelled")}>Cancel</Do></div>}
        </li>))}</ul>
    </Section>
  );
}

export default function LeadDetail() {
  const { id } = useParams();
  return <Lead key={id} id={id} />;
}

function Lead({ id }) {
  const nav = useNavigate();
  const { ask } = useDialog();
  const { can, user } = useAuth();
  const { refresh } = useCounts();
  const g = useGet(`/leads/${id}`);
  const win = useWindow();
  const reload = () => { refresh(); return g.reload(); };
  const save = (body, said) => act(async () => { await patch(`/leads/${id}`, body); await reload(); }, said);
  return (
    <Load of={g} what="This enquiry" back="/erp/leads">{(l) => {
      const w = can("leads", "w") && !l.anonymised;
      const closed = ["won", "lost"].includes(l.stage);
      const forget = async () => {
        const reason = await ask({ title: "Remove this person's data?", body: "Only when the customer asks for it. Name, number, email and notes are removed for good; the figures stay.", label: "How did they ask?", okLabel: "Remove the data", tone: "danger" });
        if (reason && await act(() => post(`/leads/${id}/anonymise`, { confirm: true, reason }), "Personal data removed")) reload();
      };
      return (
        <div className="space-y-4 sm:space-y-6" data-testid="lead-detail">
          <PageHeader back={["/erp/leads", "Enquiries"]} title={l.name} sub={<>{l.code}{l.phone && ` · ${phoneText(l.phone)}`}{l.email && ` · ${l.email}`}</>}>
            <ContactButtons phone={l.phone} text={`Hello ${l.name}, this is ${user.name} from Sellandiamman Estates.`} />
            {w && <button type="button" className="btn-line btn-sm" onClick={() => win.open("activity")} data-testid="log-activity-btn">Note a call</button>}
            {l.open_deal ? <Link className="btn-dark btn-sm" to={`/erp/deals/${l.open_deal}`}>Open the deal</Link> : w && can("deals", "w") && !closed && <button type="button" className="btn-dark btn-sm" onClick={() => win.open("convert")} data-testid="convert-deal-btn">Start a deal</button>}
            <More items={[w && ["Edit", () => win.open("edit"), { testid: "edit-lead-btn" }], l.customer_id && can("customers") && ["Customer record", null, { to: `/erp/customers/${l.customer_id}` }], can("leads", "a") && !l.anonymised && ["Remove personal data", forget, { danger: true, testid: "anonymise-btn" }]]} />
          </PageHeader>
          {l.anonymised && <p className="panel bg-slate-100 p-3 text-sm text-slate-600" data-testid="lead-anonymised">Personal data was removed at the customer's request.</p>}
          <div className="grid items-start gap-4 sm:gap-6 xl:grid-cols-[1.35fr_1fr]">
            <div className="min-w-0 space-y-4 sm:space-y-6">
              <Section title="What they want" actions={<Badge v={l.stage} testid="lead-stage-badge" />}>
                {l.requirements && <p className="mb-4 whitespace-pre-line text-sm text-slate-800">{l.requirements}</p>}
                <Facts items={[["Wants to", label(l.interest)], ["Budget", l.budget_max ? `${l.budget_min ? `${inrShort(l.budget_min)} to ` : "up to "}${inrShort(l.budget_max)}` : null], ["Where", l.preferred_locations], ["Call back", l.next_follow_up ? <span key="f" className={l.next_follow_up < nowLocal() ? "font-medium text-red-700" : ""}>{fmtDateTime(l.next_follow_up)}</span> : null], ["With", l.assigned_name || "Nobody yet"],
                  ["Came through", label(l.source)], ["Is a", label(l.customer_type)], ["Prefers", label(l.preferred_contact)], ["Agreed to offers", l.consent?.marketing ? "Yes" : "No"], l.organization && ["Company", l.organization], l.lost_reason && ["Lost because", label(l.lost_reason)]]} />
                {l.properties?.length > 0 && <div className="mt-4 border-t border-slate-100 pt-2"><p className="text-xs text-slate-500">Asked about</p>{l.properties.map((p) => <Line key={p.id} to={`/erp/properties/${p.id}`} title={p.title} sub={`${p.listing_id || p.code} · ${label(p.status)}`} />)}</div>}
                {w && <div className="mt-4 grid gap-3 border-t border-slate-100 pt-4 sm:grid-cols-2">
                  <label className="block"><span className="lbl">Stage</span><select className="inp" value={l.stage} onChange={(e) => (e.target.value === "lost" ? win.open("lost") : save({ stage: e.target.value }, "Stage changed"))} data-testid="lead-stage-select">{[...OPEN_STAGES, "lost", ...(l.stage === "won" ? ["won"] : [])].map((s) => <option key={s} value={s}>{label(s)}</option>)}</select></label>
                  {user.role !== "sales_agent" && <div><span className="lbl">Given to</span><button type="button" className="inp flex justify-between text-left" onClick={() => win.open("assign")} data-testid="lead-assign-btn">{l.assigned_name || "Nobody yet"}<span className="text-slate-500">Change</span></button></div>}
                </div>}
              </Section>
              {can("properties") && !l.anonymised && !closed && <Matches lead={l} onShared={reload} />}
              <Visits lead={l} w={w} reload={reload} open={win.open} />
              {l.deals?.length > 0 && <Section title="Deals">{l.deals.map((d) => <Line key={d.id} to={can("deals") ? `/erp/deals/${d.id}` : undefined} title={d.title} sub={d.code} right={<Badge v={d.stage} />} />)}</Section>}
              <DocsPanel kind="lead" id={l.id} />
            </div>
            <Section title="What happened" testid="activity-section">
              <History items={l.activities.map((a) => ({ id: a.id, text: <>{a.kind === "duplicate_enquiry" && <b>Asked again. </b>}{a.asked?.property_title && <Link className="underline" to={`/erp/properties/${a.asked.property_id}`}>{a.asked.property_title}</Link>}{a.asked?.property_title && ": "}{a.notes}{a.outcome && <span className="block text-slate-600">Outcome: {a.outcome}</span>}</>, meta: `${label(a.kind)} · ${a.user_name} · ${fmtDateTime(a.created_at)}` }))} />
            </Section>
          </div>
          <FormDialog {...win.is("edit")} title="Edit the enquiry" edit fields={leadFields(false).filter((x) => x.name !== "source")} initial={{ ...l, marketing_consent: !!l.consent?.marketing }} onSubmit={async (v) => { await patch(`/leads/${id}`, v); await reload(); }} />
          <FormDialog {...win.is("activity")} title="Note a call or message" initial={{ kind: "call", next_follow_up: l.next_follow_up || "" }} fields={[{ name: "kind", label: "What", type: "select", required: true, options: options([["call", "Call"], ["whatsapp", "WhatsApp"], ["meeting", "Meeting"], ["email", "Email"], ["sms", "SMS"], ["note", "Note to ourselves"]]) }, { name: "outcome", label: "Outcome", placeholder: "Will visit on Sunday" }, { name: "notes", label: "What was said", type: "textarea", required: true }, { name: "next_follow_up", label: "Call back on", type: "datetime-local", hint: "Clear it when no call back is needed." }]}
            onSubmit={async (v, once, all) => { await post(`/leads/${id}/activities`, { ...v, clear_follow_up: !!l.next_follow_up && !all.next_follow_up }, { once }); await reload(); }} />
          <FormDialog {...win.is("visit")} title="Plan a site visit" initial={{ property_id: l.property_id }} fields={[{ name: "property_id", label: "Property", type: "find", kind: "property", required: true, full: true, text: l.properties?.find((p) => p.id === l.property_id)?.title }, { name: "scheduled_at", label: "Day and time", type: "datetime-local", required: true, min: nowLocal() }, { name: "notes", label: "Note" }]} onSubmit={async (v, once) => { await post(`/leads/${id}/site-visits`, v, { once }); await reload(); }} />
          <FormDialog {...win.is("confirm")} title="When is the visit?" note={win.data?.property_title} submitLabel="Confirm" initial={{ scheduled_at: win.data?.scheduled_at?.slice(0, 16) }} fields={[{ name: "scheduled_at", label: "Day and time", type: "datetime-local", required: true, full: true, hint: "Tell the customer as well. The person who goes along is notified." }]} onSubmit={async (v) => { await patch(`/site-visits/${win.data.id}`, { status: "scheduled", scheduled_at: v.scheduled_at }); await reload(); }} />
          <FormDialog {...win.is("lost")} title="Why was it lost?" submitLabel="Mark as lost" fields={[{ name: "lost_reason", label: "Reason", type: "select", required: true, options: LOST, full: true }]} onSubmit={async (v) => { await patch(`/leads/${id}`, { stage: "lost", lost_reason: v.lost_reason }); await reload(); }} />
          <FormDialog {...win.is("assign")} title="Give this enquiry to" fields={[{ name: "assigned_to", label: "Person", type: "find", kind: "staff", only: staffFor("leads"), full: true, text: l.assigned_name, hint: "They are notified, and take over its site visits." }]} edit initial={{ assigned_to: l.assigned_to }} onSubmit={async (v) => { await patch(`/leads/${id}`, v); await reload(); }} />
          <FormDialog {...win.is("convert")} title="Start a deal" submitLabel="Start the deal" initial={{ deal_type: { rent: "rent", lease: "lease" }[l.interest] || "sale", property_id: l.property_id }} fields={[{ name: "property_id", label: "Property", type: "find", kind: "property", required: true, full: true, text: l.properties?.find((p) => p.id === l.property_id)?.title }, { name: "deal_type", label: "Kind", type: "select", required: true, options: DEAL_TYPES }]} onSubmit={async (v, once) => nav(`/erp/deals/${(await post(`/leads/${id}/convert`, v, { once })).id}`)} />
        </div>
      );
    }}</Load>
  );
}
