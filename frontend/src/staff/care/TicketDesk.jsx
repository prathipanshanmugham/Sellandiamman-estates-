import { Link, useParams } from "react-router-dom";
import { patch, post } from "../../shared/api";
import { act, useDialog } from "../../shared/dialogs";
import { FormDialog, staffFor, useWindow } from "../../shared/form";
import { fmtDate, fmtDateTime, inr, label, options, phoneText } from "../../shared/format";
import { useGet, useShared } from "../../shared/load";
import { useAuth } from "../../shared/session";
import { PRIORITY, priorityText, Reply, Stars, Talk, TicketBadge, TicketFiles, TypePicker } from "../../shared/tickets";
import { Do, Facts, Line, Load, PageHeader, Section } from "../../shared/view";
import { More } from "../../shared/ui/more";
import { useCounts } from "../Layout";
import { ContactButtons } from "../../shared/contact";
import { JobBadge, PAYER } from "./Repairs";

const ACTIVE = ["open", "acknowledged", "in_progress", "on_hold"];
const STEP = { acknowledged: "We have seen it", in_progress: "Start on it", on_hold: "Put on hold", resolved: "It is done", closed: "Close it" };

export default function TicketDesk() {
  const { id } = useParams();
  return <Desk key={id} id={id} />;
}

function Desk({ id }) {
  const { can, user } = useAuth();
  const { ask, confirm } = useDialog();
  const { refresh } = useCounts();
  const g = useGet(`/tickets/${id}`);
  const meta = useShared("/tickets/options", { categories: [], flow: {} });
  const win = useWindow();
  const reload = () => { refresh(); return g.reload(); };
  const save = (body, said) => act(async () => { await patch(`/tickets/${id}`, body); await reload(); }, said);
  return (
    <Load of={g} what="This request" back="/erp/tickets">{(t) => {
      const w = can("maintenance", "w");
      const now = new Date().toISOString();
      const active = ACTIVE.includes(t.status);
      const steps = (meta.flow[t.status] || []).filter((s) => STEP[s]);
      const main = { open: "in_progress", acknowledged: "in_progress", in_progress: "resolved", on_hold: "in_progress", resolved: "closed" }[t.status];
      const phone = t.customer?.phone || t.lease?.tenant_phone;
      const move = async (to) => {
        if (to === "resolved" || to === "on_hold") {
          const note = await ask({ title: to === "resolved" ? "What was done?" : "Why on hold?", body: "The customer reads this.", label: "Message", type: "textarea", required: false, okLabel: to === "resolved" ? "It is done" : "Put on hold" });
          if (note !== null) save({ status: to, note: note || undefined }, to === "resolved" ? "Done. The customer is asked if they are happy with it." : "On hold");
        } else save({ status: to }, "Changed");
      };
      const cancel = async () => { const note = await ask({ title: "Cancel this request?", body: `${t.raised_by?.name || "The customer"} is told.${t.work_order ? " The repair job is cancelled too." : ""}`, label: "Why, for the customer", type: "textarea", okLabel: "Cancel the request", cancelLabel: "Keep it", tone: "danger" }); if (note) save({ status: "cancelled", note }, "Cancelled"); };
      const reopen = async () => { if (await confirm({ title: "Open it again?", body: "The customer is told that we are back on it.", okLabel: "Open it" })) save({ status: "in_progress" }, "Open again"); };
      return (
        <div data-testid="ticket-desk">
          <PageHeader back={["/erp/tickets", "Service requests"]} title={<span data-testid="ticket-title">{t.title}</span>} sub={<span className="flex flex-wrap items-center gap-x-2 gap-y-1"><TicketBadge status={t.status} staff testid="ticket-status" />{t.code} · {t.category_label} · {t.raised_by?.name}, {fmtDateTime(t.created_at)}</span>}>
            {w && main && (t.status !== "closed") && <Do className="btn-dark btn-sm" onClick={() => move(main)} data-testid={`ticket-to-${main}`}>{t.status === "on_hold" ? "Go on with it" : STEP[main]}</Do>}
            {w && !t.assigned_to && active && <Do className="btn-line btn-sm" onClick={() => save({ assigned_to: user.id }, "It is yours")}>I will take it</Do>}
            <ContactButtons phone={phone} text={`Hello ${t.customer?.name || t.raised_by?.name || ""}, about your request ${t.code}: ${t.title}.`} />
            <More items={w ? [...steps.filter((s) => s !== main).map((s) => [s === "in_progress" && ["resolved", "closed"].includes(t.status) ? "Open it again" : STEP[s], s === "in_progress" && ["resolved", "closed"].includes(t.status) ? reopen : () => move(s), { testid: `ticket-to-${s}` }]), t.property_id && !t.work_order && active && ["Send a vendor (repair job)", () => win.open("job"), { testid: "ticket-wo-btn" }], (meta.flow[t.status] || []).includes("cancelled") && ["Cancel the request", cancel, { danger: true, testid: "ticket-to-cancelled" }]] : []} />
          </PageHeader>
          {active && (t.overdue || t.reply_overdue) && <p className="mb-4 rounded-sm bg-red-50 p-3 text-sm text-red-900">{t.overdue ? `It should have been done by ${fmtDateTime(t.due_at)}.` : `An answer was due by ${fmtDateTime(t.respond_by)}.`}</p>}
          <div className="grid items-start gap-4 sm:gap-6 lg:grid-cols-[minmax(0,1fr)_340px]">
            <div className="min-w-0 space-y-4 sm:space-y-6">
              <Section title="Conversation">
                {t.description && !t.messages.some((m) => m.text === t.description) && <p className="mb-4 whitespace-pre-line rounded-sm bg-slate-50 p-3 text-sm text-slate-800">{t.description}</p>}
                <Talk messages={t.messages} staff /><TicketFiles files={t.files} link={(f) => `/documents/${f.id}/link`} />
                {w && t.status !== "cancelled" && <Reply path={`/tickets/${id}`} to={t.raised_by?.name || "the customer"} notes onSent={reload} />}
              </Section>
              {t.rating && <Section title="How they rate it"><Stars value={t.rating.stars} size={18} />{t.rating.comment && <p className="mt-2 text-sm text-slate-700">“{t.rating.comment}”</p>}</Section>}
            </div>
            <div className="min-w-0 space-y-4 sm:space-y-6">
              {t.work_order && <Section title="Repair job" testid="ticket-wo"><Line to={`/erp/maintenance?open=${t.work_order.id}`} title={t.work_order.vendor_name || "No vendor yet"} sub={`${t.work_order.code}${t.work_order.due_date ? ` · planned ${fmtDate(t.work_order.due_date)}` : ""}${t.work_order.actual_cost != null ? ` · ${inr(t.work_order.actual_cost)}` : t.work_order.quote_amount != null ? ` · quote ${inr(t.work_order.quote_amount)}` : ""}`} right={<JobBadge j={t.work_order} />} /><p className="hint">When the job is finished, this request is done too and the customer is asked to rate it.</p></Section>}
              <Section title="Who and how soon" actions={w && <button type="button" className="btn-line btn-sm" onClick={() => win.open("edit")} data-testid="ticket-edit">Change</button>}>
                <Facts cols="grid-cols-2" items={[["With", t.assigned_name || <span key="n" className="text-amber-700">Nobody yet</span>], ["How soon", priorityText(t.priority)], ["Answered", t.first_response_at ? fmtDateTime(t.first_response_at) : `By ${fmtDateTime(t.respond_by)}`], t.resolved_at ? ["Done", fmtDateTime(t.resolved_at)] : active && ["To be done by", fmtDateTime(t.due_at)], ["Came by", label(t.channel)], t.preferred_time && ["Good time to come", t.preferred_time], ["Spare key", t.permission_to_enter ? "We may go in" : "Ask first"]]} />
              </Section>
              <Section title="About">
                {t.property_id && <Line to={can("properties") ? `/erp/properties/${t.property_id}` : undefined} title={t.property_title} sub={t.property_code} />}
                {t.lease && <Line to={can("leases") ? `/erp/leases/${t.lease.id}` : undefined} title={`Lease of ${t.lease.tenant_name}`} sub={t.lease.code} />}
                {t.customer && <Line to={can("customers") ? `/erp/customers/${t.customer.id}` : undefined} title={t.customer.name} sub={[phoneText(t.customer.phone), t.customer.language && t.customer.language !== "english" && `speaks ${label(t.customer.language)}`].filter(Boolean).join(" · ")} />}
                {!t.property_id && !t.lease && !t.customer && <p className="text-sm text-slate-500">{t.raised_by?.name}</p>}
              </Section>
            </div>
          </div>
          <FormDialog {...win.is("edit")} title="Change the request" edit initial={{ assigned_to: t.assigned_to, priority: t.priority, category: t.category }} fields={[{ name: "assigned_to", label: "With", type: "find", kind: "staff", only: staffFor("maintenance"), text: t.assigned_name, full: true }, { name: "priority", label: "How soon", type: "select", required: true, options: PRIORITY, full: true }]} onSubmit={async (v, once, all) => { const body = { ...v, ...("assigned_to" in v ? { assigned_to: v.assigned_to || "" } : {}), ...(all.category !== t.category ? { category: all.category } : {}) }; if (Object.keys(body).length) await patch(`/tickets/${id}`, body); await reload(); }}>{(v, change) => <div><label className="lbl" htmlFor="tk-type">Kind of request</label><TypePicker types={meta.categories} value={v.category} onChange={(category) => change({ category })} /></div>}</FormDialog>
          <FormDialog {...win.is("job")} title="Send a vendor" submitLabel="Make the job" initial={{ charge_to: t.lease && ["service", "cleaning"].includes(t.group) ? "tenant" : "owner" }} fields={[{ name: "vendor_id", label: "Vendor", type: "find", kind: "vendor", full: true, hint: "Blank: choose later" }, { name: "due_date", label: "Planned for", type: "date" }, { name: "quote_amount", label: "Their price", type: "money", min: 0 }, { name: "charge_to", label: "Who pays", type: "select", required: true, options: options(Object.entries(PAYER)), full: true }]} onSubmit={async (v, once) => { await post(`/tickets/${id}/work-order`, v, { once }); await reload(); }} />
        </div>
      );
    }}</Load>
  );
}
