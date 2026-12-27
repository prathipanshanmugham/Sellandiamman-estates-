import { Link } from "react-router-dom";
import { patch } from "../../shared/api";
import { act, useDialog } from "../../shared/dialogs";
import { FormDialog, useWindow } from "../../shared/form";
import { fmtDate, fmtDateTime, phoneText } from "../../shared/format";
import { mapsUrl, telLink, waLink } from "../../shared/links";
import { useListPage } from "../../shared/load";
import { useAuth } from "../../shared/session";
import { Badge, Chips, DataTable, Do, PageHeader } from "../../shared/view";
import { More } from "../../shared/ui/more";
import { useCounts } from "../Layout";
import { VISIT_TIMES } from "../parts/choices";

export default function Visits() {
  const { can } = useAuth();
  const { counts, refresh } = useCounts();
  const { ask } = useDialog();
  const win = useWindow();
  const { f, set, list } = useListPage("/site-visits", { status: "upcoming" });
  const again = () => { list.reload(); refresh(); };
  const mark = (v, body, said) => act(async () => { await patch(`/site-visits/${v.id}`, body); again(); }, said);
  const done = async (v) => { const feedback = await ask({ title: `${v.lead_name}: how did it go?`, label: "What the customer said", type: "textarea", required: false, okLabel: "Visit is done" }); if (feedback !== null) mark(v, { status: "completed", feedback }, "Visit is done"); };
  return (
    <div>
      <PageHeader title="Site visits" />
      <Chips value={f.status} onChange={(status) => set({ status })} testid="visit-status" items={[["upcoming", "Coming up"], ["waiting", "To confirm", counts.visit_requests || 0], ["overdue", "Without a result", counts.visits_done || 0], ["completed", "Done"], ["no_show", "Did not come"], ["cancelled", "Cancelled"]]} />
      <DataTable list={list} testid="visits-table" empty="No visits here." columns={[
        { key: "scheduled_at", label: "When", m: "top", render: (v) => (v.status === "requested" ? <>{fmtDate(v.scheduled_at)} {VISIT_TIMES[v.preferred_slot] || ""}</> : fmtDateTime(v.scheduled_at)) },
        { key: "lead_name", label: "Customer", m: "title", render: (v) => <Link className="hover:underline" to={`/erp/leads/${v.lead_id}`}>{v.lead_name}</Link> },
        { key: "property_title", label: "Property", m: "wide", render: (v) => <><Link className="hover:underline" to={`/erp/properties/${v.property_id}`}>{v.property_title}</Link><span className="block text-xs text-slate-500">{v.property_code} · <a className="underline" href={mapsUrl(null, null, v.property_title)} target="_blank" rel="noopener noreferrer">Find on the map</a></span></> },
        { key: "lead_phone", label: "Mobile", m: "wide", render: (v) => (v.lead_phone ? <span className="flex flex-wrap items-center gap-x-4"><a className="tap underline" href={telLink(v.lead_phone)}>{phoneText(v.lead_phone)}</a><a className="tap underline" href={waLink(v.lead_phone, `Hello ${v.lead_name}, about your visit to ${v.property_title}.`)} target="_blank" rel="noopener noreferrer">WhatsApp</a></span> : "-") },
        { key: "status", label: "Status", m: "badge", render: (v) => <Badge v={v.status} /> },
        { key: "do", label: "", render: (v) => (can("leads", "w") && ["requested", "scheduled"].includes(v.status) ? <div className="flex flex-wrap gap-2">
          {v.status === "requested" ? <><button type="button" className="btn-dark btn-sm" onClick={() => win.open("time", v)} data-testid="confirm-visit-btn">Confirm a time</button><Do className="btn-line btn-sm" onClick={() => mark(v, { status: "cancelled" }, "Request declined")}>Decline</Do></>
            : <><Do className="btn-dark btn-sm" onClick={() => done(v)}>Visit is done</Do><button type="button" className="btn-line btn-sm" onClick={() => win.open("time", v)}>Another time</button>
              <More small items={[["They did not come", () => mark(v, { status: "no_show" }, "Marked: they did not come")], ["Cancel the visit", () => mark(v, { status: "cancelled" }, "Visit cancelled"), { danger: true }]]} /></>}</div> : v.feedback || "") }]} />
      <FormDialog {...win.is("time")} title="When is the visit?" note={win.data && `${win.data.lead_name} · ${win.data.property_title}`} submitLabel="Confirm" initial={{ scheduled_at: win.data?.scheduled_at?.slice(0, 16) }} fields={[{ name: "scheduled_at", label: "Day and time", type: "datetime-local", required: true, full: true, hint: "Tell the customer as well. The person who goes along is notified." }]} onSubmit={async (v) => { await patch(`/site-visits/${win.data.id}`, { status: "scheduled", scheduled_at: v.scheduled_at }); again(); }} />
    </div>
  );
}
