import { useNavigate, useSearchParams } from "react-router-dom";
import { post } from "../../shared/api";
import { FormDialog, staffFor } from "../../shared/form";
import { fmtWhen, options, plural } from "../../shared/format";
import { useGet, useListPage, useShared } from "../../shared/load";
import { useAuth } from "../../shared/session";
import { GROUPS, PRIORITY, priorityText, TicketBadge, TypePicker } from "../../shared/tickets";
import { Badge, Chips, DataTable, Filters, PageHeader, Pick, SearchBox } from "../../shared/view";

const WHO = { tenant: "Tenant", owner: "Owner", buyer: "Buyer", investor: "Investor", staff: "Staff" };
const CAME = options([["phone", "Phone call"], ["whatsapp", "WhatsApp"], ["walk_in", "In person"], ["email", "Email"], ["staff", "We saw it ourselves"]]);

function LogRequest({ open, onClose, types }) {
  const nav = useNavigate();
  const { can } = useAuth();
  const [params] = useSearchParams();
  const lease = useGet(open && params.get("lease") && can("leases") ? `/leases/${params.get("lease")}` : null).data;
  const pid = params.get("property");
  if (open && params.get("lease") && can("leases") && !lease) return null;
  return (
    <FormDialog open={open} onClose={onClose} title="Log a request" note="For a customer who called or wrote. They see it in their portal too." wide initial={{ priority: "medium", channel: "phone", about: lease || can("leases") ? "lease" : "property", lease_id: lease?.id || null, property_id: pid || null, permission_to_enter: false }}
      fields={[can("leases") && { name: "about", label: "Who is it for?", type: "select", required: true, options: options([["lease", "A tenant"], ["customer", "Another customer"], ["property", "A property, no customer"]]) }, { name: "lease_id", label: "Tenant", type: "find", kind: "lease", params: { status: "active" }, required: true, text: lease?.tenant_name, when: (v) => v.about === "lease" }, can("customers") && { name: "customer_id", label: "Customer", type: "find", kind: "customer", required: true, when: (v) => v.about === "customer" }, { name: "property_id", label: "Property", type: "find", kind: "property", required: false, when: (v) => v.about !== "lease" },
        { name: "title", label: "What is it about, in a few words", required: true, full: true, max: 160, placeholder: "Kitchen tap leaks" }, { name: "description", label: "Details", type: "textarea", max: 3000 }, { name: "priority", label: "How soon", type: "select", required: true, options: PRIORITY }, { name: "channel", label: "Came by", type: "select", required: true, options: CAME }, { name: "assigned_to", label: "Give to", type: "find", kind: "staff", only: staffFor("maintenance"), hint: "Blank: the property's manager" }, { name: "preferred_time", label: "Good time to come", max: 120 }, { name: "permission_to_enter", label: "We may go in with the spare key", type: "checkbox" }].filter(Boolean)}
      onSubmit={async ({ about, ...v }, once, all) => {
        if (!all.category) throw new Error("Choose what kind of request it is.");
        nav(`/erp/tickets/${(await post("/tickets", { ...v, category: all.category }, { once })).id}`);
      }}>{(v, patch) => <div><label className="lbl" htmlFor="tk-type">Kind of request *</label><TypePicker types={types} value={v.category} onChange={(category) => patch({ category })} /></div>}</FormDialog>
  );
}

export default function Tickets() {
  const { can } = useAuth();
  const { f, set, list } = useListPage("/tickets", { status: "active", category: "", mine: "", q: "", new: "", lease: "", property: "" }, { ui: ["new", "lease", "property"], every: { status: "" } });
  const types = useShared("/tickets/options", { categories: [] }).categories;
  const n = useGet("/tickets/stats", { at: list.total }).data || {};
  return (
    <div>
      <PageHeader title="Service requests" sub={n.rated ? `Customers rate our work ${n.avg_rating} out of 5 (${plural(n.rated, "rating")}).` : "Repairs, cleaning, papers and questions from customers. They read your answers in their portal."}>{can("maintenance", "w") && <button type="button" className="btn-dark" onClick={() => set({ new: "1" })} data-testid="new-ticket-btn">Log a request</button>}</PageHeader>
      <Chips value={f.status} onChange={(status) => set({ status })} testid="tk-status" items={[["active", "Open", n.active], ["new", "New", n.new], ["unread", "Unread", n.unread], ["unanswered", "Not answered yet", n.unanswered], ["overdue", "Late", n.overdue], ["done", "Done", n.done], ["", "All"]]} />
      <Filters><SearchBox value={f.q} onChange={(q) => set({ q })} placeholder="Request, home, person or number" className="sm:!w-80" /><Pick all="Every kind" value={f.category} onChange={(category) => set({ category })} options={types.map((t) => ({ value: t.key, label: `${GROUPS[t.group] || ""}: ${t.label}` }))} className="sm:max-w-xs" /><label className="tap flex items-center gap-2 text-sm"><input type="checkbox" checked={!!f.mine} onChange={(e) => set({ mine: e.target.checked ? "true" : "" })} />Only mine</label></Filters>
      <DataTable list={list} testid="tickets-table" to={(t) => `/erp/tickets/${t.id}`} empty="No requests here." columns={[
        { key: "code", label: "Number", m: "top", render: (t) => <span className="whitespace-nowrap">{t.unread_staff && <span className="mr-1.5 inline-block h-2 w-2 rounded-full bg-brand-red align-middle" aria-label="Unread" />}{t.code}</span> },
        { key: "title", label: "Request", m: "title", render: (t) => <>{t.title}<span className="block text-xs text-slate-500">{t.category_label} · {WHO[t.raised_by?.role] || ""} {t.raised_by?.name}</span></> }, { key: "property_title", label: "Home or shop", m: "wide", render: (t) => t.property_title || "-" },
        { key: "priority", label: "How soon", render: (t) => (["urgent", "high"].includes(t.priority) ? <Badge v={t.priority} text={priorityText(t.priority)} /> : priorityText(t.priority)) }, { key: "assigned_name", label: "With", render: (t) => t.assigned_name || <span className="text-amber-700">Nobody yet</span> }, { key: "last_message_at", label: "Last news", render: (t) => <>{fmtWhen(t.last_message_at)}{(t.overdue || t.reply_overdue) && <span className="block text-xs font-medium text-red-700">{t.overdue ? "Late" : "Answer is late"}</span>}</> },
        { key: "status", label: "Status", m: "badge", render: (t) => <TicketBadge status={t.status} staff /> }]} />
      {f.new && <LogRequest open types={types} onClose={() => set({ new: "", lease: "", property: "", page: f.page })} />}
    </div>
  );
}
