import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { patch, post } from "../../shared/api";
import { act, useDialog } from "../../shared/dialogs";
import { FormDialog, useWindow } from "../../shared/form";
import { fmtDate, fmtDateTime, inr, label, options, phoneText, today } from "../../shared/format";
import { telLink, waLink } from "../../shared/links";
import { useGet, useListPage } from "../../shared/load";
import { useAuth } from "../../shared/session";
import { priorityText } from "../../shared/tickets";
import { Badge, Chips, DataTable, Do, Facts, Filters, History, Load, Modal, PageHeader, SearchBox, Tabs } from "../../shared/view";
import { More } from "../../shared/ui/more";
import { useCounts } from "../Layout";
import { DocsPanel } from "../parts/Documents";

export const PAYER = { owner: "The owner (in their statement)", tenant: "The tenant (as a bill)", company: "Us" };
const JOB = { open: ["red", "No vendor yet"], assigned: ["blue", "Vendor chosen"], in_progress: ["blue", "Being done"], completed: ["green", "Finished"], closed: ["grey", "Closed"], cancelled: ["grey", "Cancelled"] };
export const JobBadge = ({ j, testid }) => <Badge v={j.status} tone={JOB[j.status]?.[0]} text={JOB[j.status]?.[1]} testid={testid} />;
const KINDS = options(["general", "plumbing", "electrical", "carpentry", "painting", "cleaning", "appliance", "structural"]);
const SOON = options([["low", "Can wait"], ["medium", "Normal"], ["high", "Soon"], ["urgent", "Urgent"]]);
const ACTIVE = ["open", "assigned", "in_progress"];
const isLate = (j) => ACTIVE.includes(j.status) && j.due_date && j.due_date < today();

function Job({ id, onClose, onChange }) {
  const { can } = useAuth();
  const { ask, confirm } = useDialog();
  const g = useGet(`/work-orders/${id}`);
  const vendors = useGet("/vendors");
  const win = useWindow();
  const w = can("maintenance", "w");
  const save = (body, said) => act(async () => { await patch(`/work-orders/${id}`, body); await g.reload(); onChange(); }, said);
  const cancel = async () => { const note = await ask({ title: "Cancel this job?", label: "Why", okLabel: "Cancel the job", cancelLabel: "Keep it", tone: "danger" }); if (note) save({ status: "cancelled", note }, "Cancelled"); };
  const reopen = async () => { if (await confirm({ title: "Open the job again?", body: "Its cost is taken out of the books until it is finished again.", okLabel: "Open it" })) save({ status: "in_progress" }, "Open again"); };
  return (
    <Modal open onClose={onClose} title={g.data?.title || "Repair"} note={g.data && `${g.data.code} · ${g.data.property_title}`} wide>
      <Load of={g} what="This job" compact>{(j) => {
        const v = (vendors.data || []).find((x) => x.id === j.vendor_id);
        const active = ACTIVE.includes(j.status);
        return (
          <div className="space-y-5" data-testid="workorder-detail">
            <div className="flex flex-wrap items-center gap-2"><JobBadge j={j} testid="workorder-status" />{isLate(j) && <Badge v="late" />}
              {w && <span className="ml-auto flex flex-wrap gap-2">
                {active && !j.vendor_id && <button type="button" className="btn-dark btn-sm" onClick={() => win.open("edit")}>Choose a vendor</button>}
                {j.status === "assigned" && <Do className="btn-line btn-sm" onClick={() => save({ status: "in_progress" }, "Being done")} data-testid="wo-status-in_progress">They started</Do>}
                {active && <button type="button" className={j.vendor_id ? "btn-dark btn-sm" : "btn-line btn-sm"} onClick={() => win.open("done")} data-testid="wo-status-completed">It is finished</button>}
                {j.status === "completed" && <Do className="btn-line btn-sm" onClick={() => save({ status: "closed" }, "Closed")} data-testid="wo-status-closed">Close it</Do>}
                <More small items={[["Edit", () => win.open("edit")], ["Add a note", async () => { const note = await ask({ title: "Add a note", label: "Note", type: "textarea", okLabel: "Add" }); if (note) save({ note }, "Note added"); }], j.status !== "cancelled" && !active && ["Open it again", reopen], j.status === "cancelled" && ["Open it again", () => save({ status: "open" }, "Open again")], active && ["Cancel the job", cancel, { danger: true }]]} /></span>}</div>
            {j.description && <p className="whitespace-pre-line text-sm text-slate-700">{j.description}</p>}
            <Facts items={[["Property", can("properties") ? <Link key="p" className="underline" to={`/erp/properties/${j.property_id}`}>{j.property_title}</Link> : j.property_title], ["Vendor", j.vendor_name ? <span key="v">{j.vendor_name}{v?.phone && <span className="block"><a className="underline" href={telLink(v.phone)}>{phoneText(v.phone)}</a> · <a className="underline" href={waLink(v.phone, `Hello ${v.name}, about ${j.title} at ${j.property_title} (${j.code}).`)} target="_blank" rel="noopener noreferrer">WhatsApp</a></span>}</span> : "Not chosen"], ["Planned for", j.due_date ? <span key="d" className={isLate(j) ? "font-medium text-red-700" : ""}>{fmtDate(j.due_date)}</span> : null], ["How soon", priorityText(j.priority)], ["Kind", label(j.category)], ["Their price", j.quote_amount != null ? inr(j.quote_amount) : null], ["It cost", j.actual_cost != null ? inr(j.actual_cost) : null], ["Paid by", PAYER[j.charge_to]], j.completed_on && ["Finished on", fmtDate(j.completed_on)], j.reported_by && ["Reported by", j.reported_by], j.ticket_id && ["From", <Link key="t" className="underline" to={`/erp/tickets/${j.ticket_id}`}>The customer&apos;s request</Link>]]} />
            <DocsPanel kind="work_order" id={id} title="Photos, quotes and bills" className="!p-3" />
            <History items={[...(j.history || [])].reverse().map((h) => ({ text: h.event, meta: `${h.by} · ${fmtDateTime(h.at)}` }))} />
            <FormDialog {...win.is("edit")} title="Edit the job" edit initial={j} fields={[{ name: "title", label: "What is to be done", required: true, full: true }, { name: "vendor_id", label: "Vendor", type: "find", kind: "vendor", text: j.vendor_name }, { name: "due_date", label: "Planned for", type: "date" }, { name: "quote_amount", label: "Their price", type: "money", min: 0 }, { name: "priority", label: "How soon", type: "select", required: true, options: SOON }, active && { name: "charge_to", label: "Who pays", type: "select", required: true, full: true, options: options(Object.entries(PAYER)) }, { name: "description", label: "Details", type: "textarea" }].filter(Boolean)} onSubmit={async (x) => { await patch(`/work-orders/${id}`, x); await g.reload(); onChange(); }} />
            <FormDialog {...win.is("done")} title="It is finished" submitLabel="Finish the job" note={{ owner: "The cost goes into the owner's next statement.", tenant: "The tenant gets a bill for it.", company: "The cost is booked as our own expense." }[j.charge_to]} initial={{ actual_cost: j.quote_amount ?? "", completed_on: today() }} fields={[{ name: "actual_cost", label: "What it cost", type: "money", required: true, min: 0, hint: "0 when it was free" }, { name: "completed_on", label: "Finished on", type: "date", required: true, max: today() }, { name: "note", label: "What was done", type: "textarea" }]} onSubmit={async (x) => { await patch(`/work-orders/${id}`, { status: "completed", ...x }); await g.reload(); onChange(); }} />
          </div>);
      }}</Load>
    </Modal>
  );
}

const VENDOR = [{ name: "name", label: "Name", required: true }, { name: "trade", label: "Trade", required: true, placeholder: "Plumber" }, { name: "phone", label: "Mobile", type: "tel", required: true }, { name: "gstin", label: "GSTIN", max: 15 }, { name: "notes", label: "Notes", type: "textarea" }];
function Vendors({ w, adding, onAdded }) {
  const [all, setAll] = useState(false);
  const [q, setQ] = useState("");
  const g = useGet("/vendors", { all: all ? "true" : "" });
  const [edit, setEdit] = useState(null);
  const rows = (g.data || []).filter((v) => !q || `${v.name} ${v.trade} ${v.phone}`.toLowerCase().includes(q.toLowerCase()));
  const flip = (v) => act(async () => { await patch(`/vendors/${v.id}`, { active: v.active === false }); await g.reload(); }, v.active === false ? "In use again" : "No longer offered");
  return (
    <>
      <Filters><SearchBox value={q} onChange={setQ} placeholder="Name, trade or mobile" className="sm:!w-80" /><label className="tap flex items-center gap-2 text-sm"><input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} />Also those we no longer use</label></Filters>
      <Load of={g}>{() => <DataTable rows={rows} testid="vendors-table" empty="No vendors yet." columns={[{ key: "trade", label: "Trade", m: "top" }, { key: "name", label: "Vendor", m: "title", render: (v) => <span className={v.active === false ? "text-slate-500" : ""}>{v.name}</span> }, { key: "phone", label: "Mobile", render: (v) => <a className="tap underline" href={telLink(v.phone)}>{phoneText(v.phone)}</a> }, { key: "open", label: "Open jobs", right: true }, { key: "done", label: "Finished", right: true }, { key: "paid", label: "Cost so far", right: true, render: (v) => inr(v.paid) },
        w && { key: "do", label: "", render: (v) => <div className="flex gap-2"><button type="button" className="btn-line btn-sm" onClick={() => setEdit(v)}>Edit</button><Do className="btn-line btn-sm" onClick={() => flip(v)}>{v.active === false ? "Use again" : "Stop using"}</Do></div> }].filter(Boolean)} />}</Load>
      <FormDialog open={adding || !!edit} onClose={() => { setEdit(null); onAdded(); }} title={edit ? `Edit ${edit.name}` : "Add a vendor"} edit={!!edit} initial={edit || {}} fields={VENDOR} onSubmit={async (v, once) => { if (edit) await patch(`/vendors/${edit.id}`, v); else await post("/vendors", v, { once }); await g.reload(); }} />
    </>
  );
}

export default function Repairs() {
  const { can } = useAuth();
  const { refresh } = useCounts();
  const [params] = useSearchParams();
  const { f, set, list } = useListPage("/work-orders", { tab: "jobs", status: "active", q: "", open: "", new: "", property: "" }, { ui: ["tab", "open", "new", "property"], skip: params.get("tab") === "vendors", every: { status: "" } });
  const w = can("maintenance", "w");
  const n = list.extra.counts || {};
  const jobs = f.tab !== "vendors";
  const start = useGet(f.new && jobs && f.property && can("properties") ? `/properties/${f.property}` : null).data;
  const again = () => { list.reload(); refresh(); };
  return (
    <div>
      <PageHeader title="Repairs & vendors">{w && <button type="button" className="btn-dark" onClick={() => set({ new: "1" })} data-testid={jobs ? "new-workorder-btn" : "new-vendor-btn"}>{jobs ? "Plan a repair" : "Add a vendor"}</button>}</PageHeader>
      <Tabs value={f.tab} onChange={(tab) => set({ tab, status: null, q: "" })} items={[["jobs", "Repairs"], ["vendors", "Vendors"]]} />
      {!jobs ? <Vendors w={w} adding={!!f.new} onAdded={() => set({ new: "" })} /> : <>
        <Chips value={f.status} onChange={(status) => set({ status })} testid="wo-status" items={[["active", "Open", n.active], ["late", "Late", n.late], ["done", "Finished", n.done], ["cancelled", "Cancelled"], ["", "All"]]} />
        <Filters><SearchBox value={f.q} onChange={(q) => set({ q })} placeholder="Repair, home, vendor or number" className="sm:!w-80" /></Filters>
        <DataTable list={list} testid="workorders-table" onRow={(j) => set({ open: j.id, page: f.page })} empty="No repairs here." columns={[
          { key: "code", label: "Number", m: "top" }, { key: "title", label: "Repair", m: "title", render: (j) => j.title }, { key: "property_title", label: "Home or shop", m: "wide", render: (j) => j.property_title }, { key: "vendor_name", label: "Vendor", render: (j) => j.vendor_name || <span className="text-amber-700">Not chosen</span> },
          { key: "due_date", label: "Planned for", render: (j) => <span className={isLate(j) ? "font-medium text-red-700" : ""}>{fmtDate(j.due_date)}</span> }, { key: "cost", label: "Cost", right: true, render: (j) => (j.actual_cost != null ? inr(j.actual_cost) : j.quote_amount != null ? `about ${inr(j.quote_amount)}` : "-") }, { key: "charge_to", label: "Paid by", render: (j) => label(j.charge_to) }, { key: "status", label: "Status", m: "badge", render: (j) => <JobBadge j={j} /> }]} />
        {f.open && <Job id={f.open} onClose={() => set({ open: "", page: f.page })} onChange={again} />}
        {f.new && !(f.property && !start) && <FormDialog open onClose={() => set({ new: "", property: "", page: f.page })} title="Plan a repair" initial={{ priority: "medium", charge_to: "owner", category: "general", property_id: start?.id || null }} fields={[{ name: "property_id", label: "Property", type: "find", kind: "property", required: true, full: true, text: start?.title }, { name: "title", label: "What is to be done", required: true, full: true, max: 200 }, { name: "category", label: "Kind", type: "select", required: true, options: KINDS }, { name: "priority", label: "How soon", type: "select", required: true, options: SOON }, { name: "vendor_id", label: "Vendor", type: "find", kind: "vendor", hint: "Blank: choose later" }, { name: "due_date", label: "Planned for", type: "date" }, { name: "quote_amount", label: "Their price", type: "money", min: 0 }, { name: "charge_to", label: "Who pays", type: "select", required: true, options: options(Object.entries(PAYER)) }, { name: "description", label: "Details", type: "textarea" }]} onSubmit={async (v, once) => { await post("/work-orders", v, { once }); again(); }} />}
      </>}
    </div>
  );
}
