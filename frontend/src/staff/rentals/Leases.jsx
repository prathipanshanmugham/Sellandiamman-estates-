import { useNavigate, useSearchParams } from "react-router-dom";
import { post } from "../../shared/api";
import { FormDialog, staffFor } from "../../shared/form";
import { addDays, fmtDate, inr, options, shiftMonths, today } from "../../shared/format";
import { useGet, useListPage } from "../../shared/load";
import { useAuth } from "../../shared/session";
import { Badge, Chips, DataTable, Filters, PageHeader, Pick, SearchBox } from "../../shared/view";

export const STATE = { active: ["green", "Running"], expired: ["amber", "Past its end"], ended: ["grey", "Ended"] };
export const LeaseBadge = ({ l, testid }) => { const [tone, text] = STATE[l.state || l.status] || ["grey", l.status]; return <Badge v={l.state || l.status} tone={tone} text={text} testid={testid} />; };
export const TYPES = options([["residential", "Home"], ["commercial", "Shop or office"], ["industrial", "Factory or godown"]]);
const TYPE_OF = { shop: "commercial", office: "commercial", commercial: "commercial", industrial: "industrial", warehouse: "industrial", factory_shed: "industrial" };
const lets = (p) => ["rent", "lease"].includes(p.transaction) && p.closed_as !== "sold";

/** Starts from a deal or a property when the address names one, so nothing is typed twice. */
function NewLease({ open, onClose }) {
  const nav = useNavigate();
  const { user } = useAuth();
  const [params] = useSearchParams();
  const deal = useGet(open && params.get("deal") ? `/deals/${params.get("deal")}` : null).data;
  const pid = params.get("property") || deal?.property_id;
  const prop = useGet(open && pid ? `/properties/${pid}` : null).data;
  const wait = open && ((params.get("deal") && !deal) || (pid && !prop));
  const from = (p) => (p ? { rent: p.price_unit === "per_month" ? p.price || "" : "", mgmt_fee_pct: p.mgmt_fee_pct ?? 8, lease_type: TYPE_OF[p.category] || "residential" } : {});
  const start = today();
  const initial = { lease_type: "residential", tenant_kind: "individual", start_date: start, end_date: addDays(shiftMonths(start, 11), -1), due_day: 5, escalation_pct: 5, escalation_every_months: 12, mgmt_fee_pct: 8, deposit: "", ...from(prop), ...(prop ? { property_id: prop.id } : {}), ...(deal ? { deal_id: deal.id, tenant_name: deal.buyer_name, tenant_phone: deal.buyer_phone || "", rent: deal.agreed_value || "" } : {}) };
  const months = (v) => (v.start_date && v.end_date && v.end_date > v.start_date ? Math.round(((new Date(v.end_date) - new Date(v.start_date)) / 864e5 + 1) / 30.44) : 0);
  if (wait) return null;
  return (
    <FormDialog key={`${pid || ""}${deal?.id || ""}`} open={open} onClose={onClose} title="Make a lease" wide submitLabel="Make the lease" initial={initial} onValues={(v, name, r) => (name === "property_id" && r ? from(r) : name === "start_date" && v.start_date ? { end_date: addDays(shiftMonths(v.start_date, 11), -1) } : null)}
      fields={[{ name: "property_id", label: "Property", type: "find", kind: "property", only: lets, required: true, full: true, text: prop?.title, hint: "Properties for rent or lease" }, { name: "tenant_name", label: "Tenant", required: true, max: 120 }, { name: "tenant_phone", label: "Mobile", type: "tel", required: true }, { name: "tenant_email", label: "Email", type: "email", hint: "For their portal login" }, { name: "tenant_kind", label: "Is a", type: "select", required: true, options: options([["individual", "Person"], ["business", "Business"]]) },
        { name: "start_date", label: "From", type: "date", required: true }, { name: "end_date", label: "Until", type: "date", required: true, hint: (v) => (months(v) ? `About ${months(v)} months. Eleven months is usual for homes: longer leases must be registered.` : "") }, { name: "rent", label: "Rent a month", type: "money", required: true, min: 1 }, { name: "due_day", label: "Paid by which day of the month", type: "number", required: true, min: 1, max: 28, step: 1 }, { name: "deposit", label: "Deposit agreed", type: "money", min: 0 }, { name: "lease_type", label: "Kind", type: "select", required: true, options: TYPES },
        { name: "escalation_pct", label: "Rent goes up by %", type: "number", min: 0, max: 100, hint: (v) => `After every ${v.escalation_every_months || 12} months` }, { name: "escalation_every_months", label: "Every how many months", type: "number", min: 0, max: 120, step: 1 }, { name: "mgmt_fee_pct", label: "Our fee, % of the rent", type: "number", required: true, min: 0, max: 100 }, user.role !== "property_manager" && { name: "manager_id", label: "Property manager", type: "find", kind: "staff", only: staffFor("leases") }, { name: "notes", label: "Notes", type: "textarea" }].filter(Boolean)}
      onSubmit={async (v, once) => nav(`/erp/leases/${(await post("/leases", { ...v, deal_id: deal?.id || null, deposit: v.deposit || 0, escalation_pct: v.escalation_pct || 0, escalation_every_months: v.escalation_every_months ?? 12 }, { once })).id}`)}>
      {() => <p className="text-sm text-slate-600">The property leaves the website when the lease is made.</p>}
    </FormDialog>
  );
}

export default function Leases() {
  const { can } = useAuth();
  const { f, set, list } = useListPage("/leases", { status: "active", q: "", sort: "", property_id: "", owner_id: "", new: "", property: "", deal: "" }, { ui: ["new", "property", "deal"], every: { status: "" } });
  const n = list.extra.counts || {};
  return (
    <div>
      <PageHeader title="Leases">{can("leases", "w") && <button type="button" className="btn-dark" onClick={() => set({ new: "1" })} data-testid="new-lease-btn">Make a lease</button>}</PageHeader>
      <Chips value={f.status} onChange={(status) => set({ status })} testid="lease-status" items={[["active", "Running", n.active], ["ending", "Ending within 60 days", n.ending], ["expired", "Past the end", n.expired], ["arrears", "Late with rent", n.arrears], ["ended", "Ended", n.ended], ["deposit", "Money to give back", n.deposit], ["", "All"]]} />
      <Filters><SearchBox value={f.q} onChange={(q) => set({ q })} placeholder="Tenant, mobile, home or number" className="sm:!w-80" /><Pick name="Order" value={f.sort} onChange={(sort) => set({ sort })} options={options([["", "Ends first"], ["tenant", "Tenant"], ["arrears", "Oldest late rent"], ["new", "Newest first"]])} /></Filters>
      <DataTable list={list} testid="leases-table" to={(l) => `/erp/leases/${l.id}`} empty="No leases here." columns={[
        { key: "code", label: "Number", m: "top" }, { key: "tenant_name", label: "Tenant", m: "title", render: (l) => l.tenant_name }, { key: "property_title", label: "Home or shop", m: "wide", render: (l) => l.property_title }, { key: "rent", label: "Rent", right: true, render: (l) => inr(l.rent) },
        { key: "end_date", label: "Until", render: (l) => <span className={l.state === "expired" ? "font-medium text-amber-700" : ""}>{fmtDate(l.end_date)}</span> }, { key: "arrears", label: "Late", right: true, render: (l) => (l.arrears > 0 ? <span className="font-semibold text-red-700">{inr(l.arrears)}</span> : "-") },
        f.status === "deposit" && { key: "deposit_held", label: "To give back", right: true, render: (l) => inr(l.deposit_held + l.to_refund) }, { key: "status", label: "Status", m: "badge", render: (l) => <LeaseBadge l={l} /> }].filter(Boolean)} />
      <NewLease open={!!f.new} onClose={() => set({ new: "", property: "", deal: "", page: f.page })} />
    </div>
  );
}
